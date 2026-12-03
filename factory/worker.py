import datetime,json,pathlib,sqlite3,subprocess,time,uuid,hashlib,os,urllib.request,urllib.error
root=pathlib.Path(r"C:\kplus-auto\fieldos-commercial");root.mkdir(exist_ok=True)
db=sqlite3.connect(root/"session.db",timeout=20);db.execute("pragma journal_mode=WAL")
db.execute("create table if not exists sessions(id text primary key,started text,heartbeat text,active integer)")
db.execute("create table if not exists checks(ts text,gate text,result text,evidence text)")
row=db.execute("select id,started from sessions where active=1 limit 1").fetchone()
now=lambda:datetime.datetime.now(datetime.timezone.utc).isoformat()
if row:sid,started=row
else:
 sid="fieldos-"+uuid.uuid4().hex[:12];started=now();db.execute("insert into sessions values(?,?,?,1)",(sid,started,started));db.commit()
(root/"session.json").write_text(json.dumps(dict(id=sid,started=started,benchmark_hours=24,continues_after_benchmark=True,host=os.getenv("COMPUTERNAME")),indent=2))
def gateway_heartbeat():
 """Best-effort Nexus gateway heartbeat; never raises, never blocks the cycle."""
 try:
  import ctypes
  class _S(ctypes.Structure):
   _fields_=[("dwLength",ctypes.c_ulong),("dwMemoryLoad",ctypes.c_ulong),("ullTotalPhys",ctypes.c_ulonglong),("ullAvailPhys",ctypes.c_ulonglong),("ullTotalPageFile",ctypes.c_ulonglong),("ullAvailPageFile",ctypes.c_ulonglong),("ullTotalVirtual",ctypes.c_ulonglong),("ullAvailVirtual",ctypes.c_ulonglong),("ullAvailExtendedVirtual",ctypes.c_ulonglong)]
  s=_S();s.dwLength=ctypes.sizeof(_S);ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(s));avail_mb=int(s.ullAvailPhys//(1024*1024))
 except Exception:avail_mb=0
 url=os.environ.get("KERNEL_NEXUS_URL","http://127.0.0.1:8768")
 token=os.environ.get("KERNEL_NEXUS_TOKEN","")
 if not token:return {"status":"NO_TOKEN"}
 body=json.dumps({"id":"asus-3tv","lane":"workspace","host":os.getenv("COMPUTERNAME","DESKTOP-3TVBVAN"),"pid":os.getpid(),"status":"IDLE","capabilities":["fieldos","autoceralynx","interoperability"],"available_memory_mb":avail_mb}).encode()
 def post(path):
  req=urllib.request.Request(url+path,data=body,headers={"Content-Type":"application/json","Authorization":"Bearer "+token},method="POST")
  with urllib.request.urlopen(req,timeout=10) as r:return r.status
 try:return {"status":"OK","http":post("/api/v1/workers/heartbeat")}
 except urllib.error.HTTPError as e:
  if e.code==404:
   try:return {"status":"REGISTERED","http":post("/api/v1/workers/register")}
   except Exception as ex:return {"status":"BLOCKED","error":type(ex).__name__+":"+str(ex)[:150]}
  return {"status":"BLOCKED","http":e.code}
 except Exception as e:return {"status":"BLOCKED","error":type(e).__name__+":"+str(e)[:150]}
def forward_receipts():
 """Best-effort forward of gateway RUNNING jobs completed in the runtime DB; never raises."""
 url=os.environ.get("KERNEL_NEXUS_URL","http://127.0.0.1:8768")
 token=os.environ.get("KERNEL_NEXUS_TOKEN","")
 if not token:return {"status":"NO_TOKEN"}
 def call(method,path,body=None):
  data=json.dumps(body).encode() if body is not None else None
  req=urllib.request.Request(url+path,data=data,headers={"Content-Type":"application/json","Authorization":"Bearer "+token},method=method)
  with urllib.request.urlopen(req,timeout=10) as r:return r.status,json.loads(r.read() or b"{}")
 try:
  _,payload=call("GET","/api/v1/jobs")
  gw_jobs=payload.get("jobs",[]) if isinstance(payload,dict) else []
 except Exception as e:return {"status":"BLOCKED","error":type(e).__name__+":"+str(e)[:150]}
 try:
  rows=db.execute("SELECT job_id,status,result_sha FROM commercial_jobs").fetchall()
 except Exception as e:return {"status":"BLOCKED","error":"db:"+type(e).__name__+":"+str(e)[:150]}
 runtime={r[0]:(r[1],r[2]) for r in rows}
 forwarded=[];skipped=[];failed=[]
 for job in gw_jobs:
  if not isinstance(job,dict) or job.get("status")!="RUNNING":continue
  jid=job.get("job_id");run=runtime.get(jid)
  if run is None or run[0]!="ACCEPTED" or not run[1]:
   skipped.append(jid);continue
  try:
   call("POST","/api/v1/jobs/"+jid+"/receipt",{"result_sha":run[1],"status":"ACCEPTED","evidence":{"source":"runtime","forwarder":"asus-3tv"},"owner":"asus-3tv"})
   forwarded.append(jid)
  except urllib.error.HTTPError as e:failed.append({"job_id":jid,"http":e.code})
  except Exception as e:failed.append({"job_id":jid,"error":type(e).__name__})
 return {"status":"OK","forwarded":forwarded,"skipped":skipped,"failed":failed}
while True:
 ts=now();checks={}
 cmdset=[("factory","sv status $PREFIX/var/service/kernel-fieldlab-factory"),("tests","cd ~/kernel-field-lab && python -m unittest discover -s tests -p 'test_*.py' -q"),("source","cd ~/kernel-field-lab && find src -type f | wc -l"),("autoceralynx_installed","pm path com.ceralynx.autoceralynx")]
 for name,cmd in cmdset:
  try:
   p=subprocess.run(["ssh","-o","BatchMode=yes","-o","ConnectTimeout=8","pixel9a-tegu",cmd],capture_output=True,text=True,timeout=110)
   checks[name]=dict(exit=p.returncode,output=(p.stdout+p.stderr)[-1500:])
  except Exception as e:checks[name]=dict(error=str(e))
 recovery={"status":"NOT_REQUIRED"}
 transport_failed=[name for name,v in checks.items() if v.get("exit")==255 and any(x in v.get("output","") for x in ("Connection timed out","No route to host","Name or service not known"))]
 if transport_failed:
  try:
   recovered=subprocess.run([os.sys.executable,str(root/"hb2_peer.py"),"--apply"],capture_output=True,text=True,timeout=95)
   recovery=json.loads(recovered.stdout) if recovered.returncode==0 else {"status":"BLOCKED","exit":recovered.returncode,"reason":recovered.stderr[-240:]}
   if recovered.returncode==0 and recovery.get("verified"):
    for name,cmd in cmdset:
     if name not in transport_failed:continue
     try:
      response=subprocess.run(["ssh","-o","BatchMode=yes","-o","StrictHostKeyChecking=yes","-o","ConnectTimeout=8","pixel9a-tegu",cmd],capture_output=True,text=True,timeout=110)
      checks[name]=dict(exit=response.returncode,output=(response.stdout+response.stderr)[-1500:],retried_after_verified_readdress=True)
     except Exception as e:checks[name]=dict(error=str(e),retried_after_verified_readdress=True)
  except Exception as e:recovery={"status":"BLOCKED","reason":type(e).__name__+":"+str(e)[:180]}
 for i in range(2,13):
  db.execute("insert into checks values(?,?,?,?)",(ts,"G"+str(i),"pending feature acceptance; tests "+("pass" if checks["tests"].get("exit")==0 else "blocked"),json.dumps(checks)))
 db.execute("update sessions set heartbeat=? where id=?",(ts,sid));db.commit()
 # Same existing ASUS benchmark process: drain only bounded, allowlisted
 # candidate jobs in the shared SQLite queue. No canonical repository writes.
 try:
  run=subprocess.run([os.sys.executable,str(root/"dispatcher.py"),"drain"],capture_output=True,text=True,timeout=120)
  drained={"exit":run.returncode,"output":(run.stdout+run.stderr)[-3500:]}
 except Exception as exc:
  drained={"error":type(exc).__name__+":"+str(exc)[:180]}
 try:
  summary=subprocess.run([os.sys.executable,str(root/"dispatcher.py"),"summary"],capture_output=True,text=True,timeout=35)
  jobs=json.loads(summary.stdout) if summary.returncode==0 else []
 except Exception:
  jobs=[]
 # Nexus gateway heartbeat: best-effort registration; a down gateway (or no
 # operator token) must never stop the HB1 checks, the drain, or the receipt.
 try:gwbeat=gateway_heartbeat()
 except Exception as exc:gwbeat={"status":"BLOCKED","error":type(exc).__name__+":"+str(exc)[:150]}
 # Nexus receipt forwarder: best-effort; a down gateway (or no token)
 # must never stop the HB1 checks, the drain, or the receipt.
 try:receipts_fwd=forward_receipts()
 except Exception as exc:receipts_fwd={"status":"BLOCKED","error":type(exc).__name__+":"+str(exc)[:150]}
 lanes={"fieldos":[{"job_id":j["job_id"],"status":j["status"]} for j in jobs if j["job_id"].startswith("g")],
        "autoceralynx":[{"job_id":j["job_id"],"status":j["status"]} for j in jobs if j["job_id"].startswith("ac-")],
        "interoperability":[{"job_id":j["job_id"],"status":j["status"]} for j in jobs if j["job_id"].startswith("joint-")]}
 receipt=dict(session=sid,heartbeat=ts,benchmark_start=started,checks=checks,transport_recovery=recovery,
              commercial_gates="unverified",route="ASUS isolated contracts; Pixel builds resource-gated",
              candidate_dispatch=drained,gatewayHeartbeat=gwbeat,receiptForwarded=receipts_fwd,app_lanes=lanes,
              autoceralynx_installed_observed=checks.get("autoceralynx_installed",{}).get("exit")==0 and "package:" in checks.get("autoceralynx_installed",{}).get("output",""),
              signed_grants_verified=False,canonical_integration_verified=False,device_workflow_verified=False)
 receipt["sha256"]=hashlib.sha256(json.dumps(receipt,sort_keys=True).encode()).hexdigest()
 (root/"latest-receipt.json").write_text(json.dumps(receipt,indent=2))
 # HB2 attaches to this same parent worker. Failure must never stop HB1.
 try:
  checkpoint=subprocess.run([os.sys.executable,str(root/"hb2_tick.py")],capture_output=True,text=True,timeout=65)
  if checkpoint.returncode!=0:
   (root/"hb2-last-error.json").write_text(json.dumps({"timestamp_utc":now(),"exit":checkpoint.returncode,"detail":(checkpoint.stdout+checkpoint.stderr)[-1000:]}))
 except Exception as exc:
  (root/"hb2-last-error.json").write_text(json.dumps({"timestamp_utc":now(),"error":type(exc).__name__+":"+str(exc)[:150]}))
 if "--once" in os.sys.argv:break
 time.sleep(900)
