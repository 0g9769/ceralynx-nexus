"""HB2: bounded identity-pinned LAN readdressing for the owner Pixel.
No broad subnet scan, blind host-key acceptance, SSH-key rotation, or bypass.
Uses already-pinned OpenSSH host identity AND approved client key.
"""
from __future__ import annotations
import argparse,datetime as dt,hashlib,ipaddress,json,os,pathlib,re,subprocess,sys
ROOT=pathlib.Path(__file__).resolve().parent
SSH=pathlib.Path.home()/".ssh"
CFG=SSH/"config"
KNOWN=SSH/"known_hosts"
HOST="pixel9a-tegu"
PIN="[192.168.1.35]:8022"
EXPECTED="AAAAC3NzaC1lZDI1NTE5AAAAIBr8erQ5wrZMYzb6fMwWnWFTTPaQlaXpcd4/vxNYORLR"
LAN=ipaddress.ip_network("192.168.1.0/24")
MARKER="HB2_IDENTITY_PINNED_PEER_DISCOVERY"
def checked(cmd,timeout=8):
 return subprocess.run(cmd,capture_output=True,text=True,timeout=timeout)
def config_ip(text):
 hit=re.search(r"(?im)^\s*Host\s+pixel9a-tegu\s*$\s*HostName\s+([0-9.]+)\s*$",text)
 if not hit:raise RuntimeError("SSH_ALIAS_OR_HOSTNAME_NOT_IN_EXPECTED_LAYOUT")
 address=ipaddress.ip_address(hit.group(1))
 if address not in LAN:raise RuntimeError("SSH_ALIAS_OUTSIDE_OWNER_LAN")
 return str(address)
def pin_is_present():
 p=checked(["ssh-keygen","-F",PIN],timeout=6)
 return p.returncode==0 and any(line.endswith("ssh-ed25519 "+EXPECTED) for line in p.stdout.splitlines())
def neighbors(current):
 candidates=[current]
 try:
  out=checked(["arp","-a"],timeout=7)
  ips=re.findall(r"\b(?:\d{1,3}\.){3}\d{1,3}\b",out.stdout)
  for raw in ips:
   try:
    ip=ipaddress.ip_address(raw)
    if ip in LAN and not ip.is_multicast and str(ip) not in candidates:candidates.append(str(ip))
   except ValueError:pass
 except (OSError,subprocess.TimeoutExpired):pass
 return candidates[:24]
def authenticated(addr,timeout=8):
 if ipaddress.ip_address(addr) not in LAN:return False
 argv=["ssh","-o","BatchMode=yes","-o","StrictHostKeyChecking=yes",
       "-o","PasswordAuthentication=no","-o","KbdInteractiveAuthentication=no",
       "-o","HostKeyAlias="+PIN,"-o","HostName="+addr,
       "-o","ConnectTimeout=4","-o","ConnectionAttempts=1",
       HOST,"printf HB2_PEER_IDENTITY_OK"]
 try:
  result=checked(argv,timeout=timeout)
  return result.returncode==0 and result.stdout.strip()=="HB2_PEER_IDENTITY_OK"
 except (OSError,subprocess.TimeoutExpired):return False
def discover(config,check=None,inventory=None):
 # Defaults resolve at call time, not import time: binding the live
 # functions as defaults meant monkeypatched substitutes never reached
 # discovery, so tests only passed when the live Pixel address matched.
 if check is None:check=authenticated
 if inventory is None:inventory=neighbors
 current=config_ip(config)
 if not pin_is_present():raise RuntimeError("PINNED_ED25519_HOST_KEY_MISSING")
 if check(current):return {"status":"HEALTHY","address":current,"changed":False,"verified":True}
 good=[x for x in inventory(current) if x!=current and check(x)]
 if len(good)!=1:
  return {"status":"BLOCKED_NO_UNIQUE_TRUSTED_HOST","matches":good,"changed":False,"verified":False}
 return {"status":"READDRESS_READY","address":good[0],"previous":current,
         "changed":False,"verified":True}
def repair(dry_run=True):
 before=CFG.read_text(encoding="utf-8")
 state=discover(before)
 if state["status"]!="READDRESS_READY" or dry_run:return state
 old=state["previous"];new=state["address"]
 found="    HostName "+old
 if before.count(found)!=1:raise RuntimeError("AMBIGUOUS_SSH_CONFIG")
 updated=before.replace(found,"    HostName "+new,1)
 if not authenticated(new):raise RuntimeError("HOST_REVALIDATION_FAILED")
 # Fingerprint consistency immediately before the atomic replacement.
 if not pin_is_present() or CFG.read_text(encoding="utf-8")!=before:raise RuntimeError("CONCURRENT_CONFIG_OR_PIN_CHANGE")
 stamp=dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
 backup=CFG.with_name("config.pre-hb2-"+stamp+".bak")
 backup.write_text(before,encoding="utf-8")
 tmp=CFG.with_suffix(".hb2-new")
 tmp.write_text(updated,encoding="utf-8")
 os.replace(tmp,CFG)
 state.update({"status":"REPAIRED","changed":True,"rollback_backup":str(backup)})
 return state
def main():
 parser=argparse.ArgumentParser()
 parser.add_argument("--apply",action="store_true")
 args=parser.parse_args()
 try: out=repair(dry_run=not args.apply)
 except Exception as exc:out={"status":"BLOCKED","reason":type(exc).__name__+":"+str(exc)[:150],"verified":False}
 out["schema"]="kernel.hb2.trusted-lan-recovery/v1"
 out["timestamp_utc"]=dt.datetime.now(dt.timezone.utc).isoformat()
 out["host_alias"]=HOST
 out["pin_alias"]=PIN
 out["strict_hostkey_checking"]=True
 out["new_keys_accepted"]=False
 out["mutated"]=bool(out.get("changed"))
 payload=json.dumps(out,sort_keys=True,indent=2)
 (ROOT/"hb2-peer-latest.json").write_text(payload+"\n",encoding="utf-8")
 print(payload)
 if out["status"] not in ("HEALTHY","READDRESS_READY","REPAIRED"):sys.exit(2)
if __name__=="__main__":main()
