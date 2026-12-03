#!/usr/bin/env python3
"""FieldOS commercial queue: bounded, lease-protected, local-only engineering jobs.
This extends the existing ASUS benchmark worker, not the Pixel APK factory.
No arbitrary shell execution, model pulls, deployments, or device mutations."""
import argparse
import datetime as dt
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import time
import subprocess
import sys

ROOT=Path(__file__).resolve().parent
DB=ROOT/"session.db"
QUEUE=(
 ("g3-workflow-packs","G3","packs",10,[]),
 ("g11-domain-fixtures","G11","fixtures",20,["g3-workflow-packs"]),
 ("g4-execution-contract","G4","execution",30,["g3-workflow-packs"]),
 ("g6-connector-contract","G6","connectors",40,["g4-execution-contract"]),
 # AutoCERALYNX owns a distinct workstream; generated artifacts are local-only.
 ("ac-intent-contract","A1","auto_intent",12,[]),
 ("ac-denial-fixtures","A2","auto_security",18,["ac-intent-contract"]),
 ("ac-recovery-contract","A3","auto_recovery",26,["ac-denial-fixtures"]),
 ("joint-fieldos-autoceralynx-interop","X1","joint_interop",45,["g6-connector-contract","ac-denial-fixtures"]),
 # Follow-on, immutable versioned jobs prove intake from canonical capabilities.
 ("ac-canonical-registry-20261118","A4","auto_registry",48,[]),
 ("ac-intent-registry-v2","A5","auto_intent_v2",50,["ac-canonical-registry-20261118"]),
 ("ac-negative-registry-v2","A6","auto_security_v2",52,["ac-intent-registry-v2"]),
 ("joint-fieldos-auto-registry-v2","X2","joint_interop_v2",55,["ac-negative-registry-v2","g6-connector-contract"]),
)
ALLOWED_KINDS={"form","verify","approval","report"}
ID_RE=re.compile(r"^[a-z][a-z0-9_-]{1,63}$")
def utc():
 return dt.datetime.now(dt.timezone.utc).isoformat()
def sha(data):
 return hashlib.sha256(data).hexdigest()
def atomic_json(path, data):
 path.parent.mkdir(parents=True,exist_ok=True)
 body=json.dumps(data,sort_keys=True,indent=2).encode("utf-8")
 tmp=path.with_suffix(path.suffix+".tmp")
 tmp.write_bytes(body)
 os.replace(tmp,path)
 return sha(body)
def connect(db=DB):
 c=sqlite3.connect(str(db),timeout=15,isolation_level=None)
 c.row_factory=sqlite3.Row
 c.execute("PRAGMA journal_mode=WAL")
 c.execute("PRAGMA busy_timeout=15000")
 c.execute("""CREATE TABLE IF NOT EXISTS commercial_jobs (
  job_id TEXT PRIMARY KEY, gate TEXT NOT NULL, handler TEXT NOT NULL,
  priority INTEGER NOT NULL, deps TEXT NOT NULL, status TEXT NOT NULL,
  attempts INTEGER NOT NULL DEFAULT 0, lease_until REAL, owner TEXT,
  result_sha TEXT, error TEXT, updated TEXT NOT NULL)""")
 c.execute("""CREATE TABLE IF NOT EXISTS commercial_events (
  seq INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT NOT NULL,
  job_id TEXT NOT NULL, event TEXT NOT NULL, detail TEXT NOT NULL)""")
 return c
def seed(c):
 for ident,gate,handler,priority,deps in QUEUE:
  c.execute("INSERT OR IGNORE INTO commercial_jobs(job_id,gate,handler,priority,deps,status,updated) VALUES (?,?,?,?,?,'READY',?)",
      (ident,gate,handler,priority,json.dumps(deps),utc()))
def claim(c, owner, now=None):
 now=time.time() if now is None else now
 c.execute("BEGIN IMMEDIATE")
 try:
  c.execute("UPDATE commercial_jobs SET status='READY',owner=NULL,lease_until=NULL,error='recovered expired lease',updated=? WHERE status='RUNNING' AND lease_until<?",(utc(),now))
  rows=c.execute("SELECT * FROM commercial_jobs WHERE status='READY' ORDER BY priority,job_id").fetchall()
  for job in rows:
   deps=json.loads(job["deps"])
   if deps:
    accepted=c.execute("SELECT job_id FROM commercial_jobs WHERE status='ACCEPTED' AND job_id IN ("+",".join("?"*len(deps))+")",deps).fetchall()
    if len(accepted)!=len(deps):
     continue
   c.execute("UPDATE commercial_jobs SET status='RUNNING',attempts=attempts+1,owner=?,lease_until=?,updated=? WHERE job_id=? AND status='READY'",
     (owner,now+300,utc(),job["job_id"]))
   c.execute("COMMIT")
   return dict(job)
  c.execute("COMMIT")
  return None
 except Exception:
  c.execute("ROLLBACK")
  raise
def packs():
 return [
  dict(pack_id="maintenance-inspection",domain="maintenance",version=1,title="Equipment inspection",
       steps=[dict(id="asset",kind="form",title="Record equipment and condition",fields=["asset_id","condition"]),
              dict(id="review",kind="approval",title="Authorise maintenance work",fields=["approved_by"]),
              dict(id="check",kind="verify",title="Independently verify result",fields=["evidence_id"]),
              dict(id="report",kind="report",title="Produce inspection record",fields=[])]),
  dict(pack_id="project-delivery",domain="project_management",version=1,title="Project milestone review",
       steps=[dict(id="milestone",kind="form",title="Record milestone and owner",fields=["milestone","owner"]),
              dict(id="review",kind="approval",title="Approve milestone release",fields=["approved_by"]),
              dict(id="check",kind="verify",title="Check acceptance evidence",fields=["evidence_id"]),
              dict(id="report",kind="report",title="Generate status report",fields=[])]),
  dict(pack_id="research-provenance",domain="research",version=1,title="Evidence-backed research",
       steps=[dict(id="question",kind="form",title="Record research question",fields=["question"]),
              dict(id="source",kind="form",title="Register source and provenance",fields=["source_uri"]),
              dict(id="check",kind="verify",title="Validate citation evidence",fields=["evidence_id"]),
              dict(id="report",kind="report",title="Compile research summary",fields=[])]),
 ]
def validate_pack(pack):
 if set(pack)!={"pack_id","domain","version","title","steps"}: raise ValueError("unknown/missing pack keys")
 if not isinstance(pack["pack_id"],str) or not ID_RE.fullmatch(pack["pack_id"]):raise ValueError("invalid pack id")
 if not isinstance(pack["domain"],str) or not re.fullmatch("[a-z_]{3,40}",pack["domain"]):raise ValueError("invalid domain")
 if type(pack["version"]) is not int or pack["version"]<1:raise ValueError("invalid version")
 if not isinstance(pack["title"],str) or not (1<=len(pack["title"])<=160):raise ValueError("invalid title")
 steps=pack["steps"]
 if not isinstance(steps,list) or not 1<=len(steps)<=30:raise ValueError("invalid steps")
 ids=set()
 for step in steps:
  if not isinstance(step,dict) or set(step)!={"id","kind","title","fields"}:raise ValueError("unknown/missing step keys")
  if not isinstance(step["id"],str) or not ID_RE.fullmatch(step["id"]) or step["id"] in ids: raise ValueError("duplicate or invalid step")
  ids.add(step["id"])
  if step["kind"] not in ALLOWED_KINDS:raise ValueError("unauthorised step kind")
  if not isinstance(step["title"],str) or not 1<=len(step["title"])<=180:raise ValueError("invalid step title")
  fields=step["fields"]
  if not isinstance(fields,list) or len(fields)>24 or any(not isinstance(x,str) or not ID_RE.fullmatch(x) for x in fields) or len(fields)!=len(set(fields)):raise ValueError("invalid fields")
 if steps[-1]["kind"]!="report":raise ValueError("missing report terminator")
 return True
def workflow_document(pack):
 validate_pack(pack)
 return {"schema":"kernel.fieldos.workflow/v1","steps":[{"id":s["id"],"kind":s["kind"],"title":s["title"],"fields":s["fields"]} for s in pack["steps"]]}
def do_packs():
 catalog=[]
 for p in packs():
  validate_pack(p)
  catalog.append({**p,"definition":workflow_document(p)})
 if len({p["pack_id"] for p in catalog})!=len(catalog):raise ValueError("duplicate pack")
 path=ROOT/"candidates"/"workflow-packs.v1.json"
 return {"artifact":str(path),"sha256":atomic_json(path,{"schema":"kernel.fieldos.workflow-pack-catalog/v1","packs":catalog}),"packs":len(catalog)}
def do_fixtures():
 path=ROOT/"candidates"/"workflow-packs.v1.json"
 obj=json.loads(path.read_text())
 results=[]
 for pack in obj["packs"]:
  validate_pack({k:pack[k] for k in ("pack_id","domain","version","title","steps")})
  results.append({"pack_id":pack["pack_id"],"domain":pack["domain"],"steps":len(pack["steps"]),
                  "simulated_states":[{"step":s["id"],"state":("awaiting_human_approval" if s["kind"]=="approval" else "not_executed")} for s in pack["steps"]],
                  "side_effects":0})
 if len({x["domain"] for x in results})<3:raise ValueError("insufficient domains")
 dest=ROOT/"candidates"/"domain-fixture-proofs.v1.json"
 return {"artifact":str(dest),"sha256":atomic_json(dest,{"schema":"kernel.fieldos.fixture-proofs/v1","provisional_only":True,"results":results}),"domains":len(results)}
def do_execution():
 doc={"schema":"kernel.fieldos.execution-contract/v1","states":["queued","awaiting_approval","running","verifying","completed","failed","cancelled"],
      "transitions":{"queued":["awaiting_approval","cancelled"],"awaiting_approval":["running","cancelled"],"running":["verifying","failed","cancelled"],"verifying":["completed","failed"],"completed":[],"failed":[],"cancelled":[]},
      "invariants":["tenant_bound","idempotency_key_unique_per_tenant","approved_before_external_effects","append_only_evidence","restart_safe_lease_expiry"],"implementation_status":"contract_only"}
 assert all(dest in doc["states"] for options in doc["transitions"].values() for dest in options)
 path=ROOT/"candidates"/"execution-contract.v1.json"
 return {"artifact":str(path),"sha256":atomic_json(path,doc),"states":len(doc["states"])}
def do_connectors():
 doc={"schema":"kernel.fieldos.connector-contract/v1","version":1,
      "request_fields":["tenant_id","principal_id","capability_id","approval_receipt","idempotency_key","args","deadline"],
      "response_fields":["request_id","status","evidence_sha256","result_ref"],
      "default_permissions":[],"untrusted_content_is_not_instruction":True,"sensitive_operations":"human_approval_required",
      "implementation_status":"contract_only"}
 path=ROOT/"candidates"/"connector-contract.v1.json"
 return {"artifact":str(path),"sha256":atomic_json(path,doc)}
# The two apps share queue semantics, not code-owner authority or device privileges.
from autoceralynx_lane import make_contract, make_denials, make_recovery, make_interop

def do_auto_intent():
 path=ROOT/"candidates"/"autoceralynx-intent-contract.v1.json"
 return {"artifact":str(path),"sha256":atomic_json(path,make_contract()),"acceptance":"isolated_contract_only"}

def do_auto_security():
 data=make_denials()
 if not data["all_denied"]:raise RuntimeError("security fixtures admitted an unsafe action")
 path=ROOT/"candidates"/"autoceralynx-security-fixtures.v1.json"
 return {"artifact":str(path),"sha256":atomic_json(path,data),"negative_cases":len(data["denials"])}

def do_auto_recovery():
 path=ROOT/"candidates"/"autoceralynx-recovery-contract.v1.json"
 return {"artifact":str(path),"sha256":atomic_json(path,make_recovery()),"live_recovery_verified":False}

def do_joint_interop():
 path=ROOT/"candidates"/"fieldos-autoceralynx-interop.v1.json"
 return {"artifact":str(path),"sha256":atomic_json(path,make_interop()),"device_executed":False}

from autoceralynx_lane import REGISTRY_SOURCE, REGISTRY_SHA256, REGISTRY

def do_auto_registry():
 data={"schema":"kernel.autoceralynx.registry-evidence/v1","source":REGISTRY_SOURCE,
       "source_sha256":REGISTRY_SHA256,"registry_version":REGISTRY["registry_version"],
       "action_count":len(REGISTRY["actions"]),"trigger_count":len(REGISTRY["triggers"]),
       "canonical_source_integrated":False,"write_authority":"not_acquired"}
 path=ROOT/"candidates"/"autoceralynx-registry-evidence-20261118.json"
 return {"artifact":str(path),"sha256":atomic_json(path,data),"action_count":len(REGISTRY["actions"])}

def do_auto_intent_v2():
 path=ROOT/"candidates"/"autoceralynx-intent-contract.v2.json"
 return {"artifact":str(path),"sha256":atomic_json(path,make_contract()),"registry_sha256":REGISTRY_SHA256}

def do_auto_security_v2():
 data=make_denials()
 if not data["all_denied"]:raise RuntimeError("SECURITY_DENIAL_REGRESSION")
 path=ROOT/"candidates"/"autoceralynx-negative-fixtures.v2.json"
 return {"artifact":str(path),"sha256":atomic_json(path,data),"negative_cases":len(data["denials"])}

def do_joint_interop_v2():
 doc=make_interop()
 doc["canonical_registry_sha256"]=REGISTRY_SHA256
 path=ROOT/"candidates"/"fieldos-autoceralynx-interop.v2.json"
 return {"artifact":str(path),"sha256":atomic_json(path,doc),"canonical_integration_verified":False}

HANDLERS={"packs":do_packs,"fixtures":do_fixtures,"execution":do_execution,"connectors":do_connectors,
 "auto_intent":do_auto_intent,"auto_security":do_auto_security,"auto_recovery":do_auto_recovery,
 "joint_interop":do_joint_interop,"auto_registry":do_auto_registry,
 "auto_intent_v2":do_auto_intent_v2,"auto_security_v2":do_auto_security_v2,
 "joint_interop_v2":do_joint_interop_v2}
def _execute_job(c,job,owner):
 jid=job["job_id"]
 try:
  result=HANDLERS[job["handler"]]()
  status="ACCEPTED";error=None
 except Exception as e:
  result={"error_type":type(e).__name__};status="BLOCKED" if job["attempts"]+1>=3 else "READY";error=str(e)[:400]
 lane="autoceralynx" if jid.startswith("ac-") else ("interoperability" if jid.startswith("joint-") else "fieldos")
 proof={"schema":"kernel.portfolio.commercial-job/v1","job_id":jid,"gate":job["gate"],"app_lane":lane,
        "result":result,"status":status,"timestamp":utc(),
        "acceptance_scope":"local source-contract candidate only; canonical integration, grant verification, Android execution and device QA not verified"}
 proof_sha=atomic_json(ROOT/"receipts"/(jid+".json"),proof)
 c.execute("UPDATE commercial_jobs SET status=?,result_sha=?,error=?,lease_until=NULL,owner=NULL,updated=? WHERE job_id=? AND status='RUNNING' AND owner=?",
           (status,proof_sha,error,utc(),jid,owner))
 c.execute("INSERT INTO commercial_events(ts,job_id,event,detail) VALUES(?,?,?,?)",(utc(),jid,status,json.dumps(result)[:3000]))
 return {"job_id":jid,"status":status,"receipt_sha256":proof_sha,"result":result}
def run_once(c,owner):
 job=claim(c,owner)
 if job is None:return {"status":"idle"}
 return _execute_job(c,job,owner)
def claim_one(c,job_id,owner,now=None):
 now=time.time() if now is None else now
 c.execute("BEGIN IMMEDIATE")
 try:
  c.execute("UPDATE commercial_jobs SET status='READY',owner=NULL,lease_until=NULL,error='recovered expired lease',updated=? WHERE status='RUNNING' AND lease_until<?",(utc(),now))
  job=c.execute("SELECT * FROM commercial_jobs WHERE job_id=?",(job_id,)).fetchone()
  if job is None:
   c.execute("COMMIT");return None
  if job["status"]!="READY":
   c.execute("COMMIT");return None
  deps=json.loads(job["deps"])
  if deps:
   accepted=c.execute("SELECT job_id FROM commercial_jobs WHERE status='ACCEPTED' AND job_id IN ("+",".join("?"*len(deps))+")",deps).fetchall()
   if len(accepted)!=len(deps):
    c.execute("COMMIT");return None
  c.execute("UPDATE commercial_jobs SET status='RUNNING',attempts=attempts+1,owner=?,lease_until=?,updated=? WHERE job_id=? AND status='READY'",
    (owner,now+300,utc(),job_id))
  c.execute("COMMIT")
  return dict(job)
 except Exception:
  c.execute("ROLLBACK");raise
def run_job(c,job_id,owner):
 job=claim_one(c,job_id,owner)
 if job is None:return {"status":"idle","job_id":job_id}
 return _execute_job(c,job,owner)
def requeue(c,job_id):
 if not ID_RE.fullmatch(job_id):raise ValueError("invalid job id")
 c.execute("BEGIN IMMEDIATE")
 try:
  row=c.execute("SELECT * FROM commercial_jobs WHERE job_id=?",(job_id,)).fetchone()
  if row is None:raise ValueError("unknown job")
  if row["status"]!="ACCEPTED":raise ValueError("only ACCEPTED jobs can be requeued, found "+row["status"])
  c.execute("UPDATE commercial_jobs SET status='READY',attempts=0,result_sha=NULL,error=NULL,lease_until=NULL,owner=NULL,updated=? WHERE job_id=?",(utc(),job_id))
  c.execute("INSERT INTO commercial_events(ts,job_id,event,detail) VALUES(?,?,?,?)",(utc(),job_id,"requeued","operator requeue ACCEPTED->READY"))
  c.execute("COMMIT")
  return {"job_id":job_id,"status":"READY","gate":row["gate"],"handler":row["handler"]}
 except Exception:
  c.execute("ROLLBACK");raise
def add_job(c,job_id,gate,handler,priority,deps):
 if not ID_RE.fullmatch(job_id):raise ValueError("invalid job id")
 if not isinstance(gate,str) or not (1<=len(gate)<=40):raise ValueError("invalid gate")
 if handler not in HANDLERS:raise ValueError("handler not allowlisted")
 if type(priority) is not int or priority<0:raise ValueError("invalid priority")
 deps=list(deps or [])
 if len(deps)!=len(set(deps)) or any(not ID_RE.fullmatch(d) for d in deps):raise ValueError("invalid deps")
 c.execute("BEGIN IMMEDIATE")
 try:
  if deps:
   found={r[0] for r in c.execute("SELECT job_id FROM commercial_jobs WHERE job_id IN ("+",".join("?"*len(deps))+")",deps).fetchall()}
   if found!=set(deps):raise ValueError("dependency job unknown")
  if c.execute("SELECT 1 FROM commercial_jobs WHERE job_id=?",(job_id,)).fetchone():raise ValueError("job already exists")
  c.execute("INSERT INTO commercial_jobs(job_id,gate,handler,priority,deps,status,updated) VALUES (?,?,?,?,?,'READY',?)",
   (job_id,gate,handler,priority,json.dumps(deps),utc()))
  c.execute("INSERT INTO commercial_events(ts,job_id,event,detail) VALUES(?,?,?,?)",(utc(),job_id,"added","operator added job as READY"))
  c.execute("COMMIT")
  return {"job_id":job_id,"status":"READY","gate":gate,"handler":handler,"priority":priority,"deps":deps}
 except Exception:
  c.execute("ROLLBACK");raise
def summary(c):
 return [dict(x) for x in c.execute("SELECT job_id,gate,status,attempts,result_sha,error FROM commercial_jobs ORDER BY priority").fetchall()]
def pending_claims(c, now=None):
 stamp=time.time() if now is None else now
 row=c.execute("SELECT COUNT(*) FROM commercial_jobs WHERE status='READY' OR (status='RUNNING' AND lease_until IS NOT NULL AND lease_until<=?)",(stamp,)).fetchone()
 return int(row[0])

def main():
 p=argparse.ArgumentParser()
 p.add_argument("command",choices=["once","drain","summary","seed","requeue","add","run-job"])
 p.add_argument("job_id",nargs="?")
 p.add_argument("gate",nargs="?")
 p.add_argument("handler",nargs="?")
 p.add_argument("priority",nargs="?",type=int)
 p.add_argument("deps",nargs="*")
 p.add_argument("--db",type=Path,default=DB)
 args=p.parse_args()
 c=connect(args.db);seed(c)
 if args.command=="requeue":
  if not args.job_id:p.error("requeue requires a job id")
  print(json.dumps(requeue(c,args.job_id),indent=2));return
 if args.command=="add":
  if not args.job_id or not args.gate or not args.handler or args.priority is None:p.error("add requires job_id gate handler priority [deps...]")
  print(json.dumps(add_job(c,args.job_id,args.gate,args.handler,args.priority,args.deps or []),indent=2));return
 if args.command=="run-job":
  if not args.job_id:p.error("run-job requires a job id")
  print(json.dumps(run_job(c,args.job_id,"asus-"+str(os.getpid())),indent=2));return
 if args.command=="summary" or args.command=="seed":print(json.dumps(summary(c),indent=2));return
 if args.command=="drain" and pending_claims(c)==0:
  # The long-running supervisor already checks source/health on its cadence.
  # No full QA replay when no new or recoverable engineering jobs exist.
  print(json.dumps({"status":"IDLE_NO_READY_JOBS","qa":"SKIPPED_NO_NEW_WORK","pending":0}))
  return
 if args.command in ("drain","once"):
  # Never admit fresh commercial candidates after a local security/lease
  # regression. The test harness itself is bound to the owned ASUS host.
  try:
   qa=subprocess.run([sys.executable,"-m","unittest","discover","-s",str(ROOT),"-p","test_*.py","-q"],
       cwd=str(ROOT),capture_output=True,text=True,timeout=120)
  except Exception as exc:
   print(json.dumps({"status":"BLOCKED_QA","reason":type(exc).__name__}),file=sys.stderr)
   raise SystemExit(3)
  if qa.returncode!=0 or "OK" not in (qa.stdout+qa.stderr):
   print(json.dumps({"status":"BLOCKED_QA","exit":qa.returncode,"excerpt":(qa.stdout+qa.stderr)[-1800:]}),file=sys.stderr)
   raise SystemExit(3)
  count=re.search("Ran ([0-9]+) tests",qa.stdout+qa.stderr)
  print(json.dumps({"gate":"ASUS_SOURCE_QA","status":"PASS","tests":int(count.group(1)) if count else None}),file=sys.stderr)
 owner="asus-"+str(os.getpid())
 if args.command=="once":print(json.dumps(run_once(c,owner),indent=2));return
 results=[]
 for _ in range(len(QUEUE)):
  r=run_once(c,owner)
  if r["status"]=="idle":break
  results.append(r)
 print(json.dumps(results,indent=2))
if __name__=="__main__":main()
