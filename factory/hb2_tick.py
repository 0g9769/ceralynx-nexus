"""HB2 cycle checkpoint extension for the EXISTING ASUS supervisor.
Distinguishes live worker health from production acceptance. No new scheduler.
"""
from __future__ import annotations
import datetime as dt,hashlib,json,pathlib,sqlite3,sys,time
ROOT=pathlib.Path(__file__).resolve().parent
DB=ROOT/"session.db"
ID="24HB2"
def iso():return dt.datetime.now(dt.timezone.utc).isoformat()
def main():
 c=sqlite3.connect(str(DB),timeout=25,isolation_level=None)
 c.row_factory=sqlite3.Row
 c.execute("pragma journal_mode=WAL")
 c.execute("""create table if not exists hb2_cycles(
 id integer primary key autoincrement,benchmark text not null,
 utc text not null,worker_source_tests text not null,
 factory text not null,dispatch text not null,transport text not null,
 recorded_json_sha256 text not null)""")
 c.execute("""create table if not exists hb2_artifacts(
 artifact_id text primary key,app_lane text not null,
 source_sha256 text not null,receipt_sha256 text,
 status text not null,canonical_merged integer not null default 0,
 device_verified integer not null default 0,writer_lease_verified integer not null default 0,
 updated_utc text not null)""")
 row=c.execute("select * from hb2_benchmark where benchmark=?",(ID,)).fetchone()
 if row is None:raise SystemExit("HB2_NOT_INITIALIZED")
 parent=json.loads((ROOT/"session.json").read_text())
 if row["parent_session"]!=parent["id"]:raise SystemExit("HB2_PARENT_SESSION_MISMATCH")
 receipt=json.loads((ROOT/"latest-receipt.json").read_text())
 if receipt["session"]!=parent["id"]:raise SystemExit("WORKER_SESSION_MISMATCH")
 checks=receipt.get("checks",{})
 score=lambda k:("PASS" if checks.get(k,{}).get("exit")==0 else "BLOCKED")
 start=dt.datetime.fromisoformat(row["started_utc"])
 checkpoint=dt.datetime.fromisoformat(row["checkpoint_utc"])
 current=dt.datetime.now(dt.timezone.utc)
 transport="CONFIRMED" if all(checks.get(k,{}).get("exit")==0 for k in ("factory","tests","source")) else "NOT_VERIFIED"
 dispatch=receipt.get("candidate_dispatch",{})
 state={
 "schema":"kernel.fieldos.autoceralynx.hb2-cycle/v1",
 "benchmark":ID,"parent_session":parent["id"],
 "started_utc":row["started_utc"],"checkpoint_utc":row["checkpoint_utc"],
 "timestamp_utc":current.isoformat(),"elapsed_seconds":max(0,int((current-start).total_seconds())),
 "checkpoint_reached":current>=checkpoint,"continues_after_checkpoint":bool(row["continue_after"]),
 "worker_source_tests":score("tests"),"factory":score("factory"),
 "dispatch":"PASS" if dispatch.get("exit")==0 else "BLOCKED",
 "transport":transport,
 "source_candidates_at_hb1":12,
 "verified_new_production_features":0,
 "canonical_merge_verified":False,
 "native_apk_admission_verified":False,
 "signed_grants_live_verified":False,
 "hb2_worker_heartbeat":receipt["heartbeat"],
 "worker_admission":"LOCAL_SOURCE_ONLY",
 "resource_route":"no_new_android_build_until_independent_battery_thermal_storage_gate",
 "accepted_artifacts":[dict(x) for x in c.execute("select artifact_id,app_lane,status,canonical_merged,device_verified from hb2_artifacts")],
 }
 body=json.dumps(state,sort_keys=True,indent=2)
 digest=hashlib.sha256(body.encode()).hexdigest()
 c.execute("BEGIN IMMEDIATE")
 try:
  c.execute("insert into hb2_cycles(benchmark,utc,worker_source_tests,factory,dispatch,transport,recorded_json_sha256) values(?,?,?,?,?,?,?)",
           (ID,state["timestamp_utc"],state["worker_source_tests"],state["factory"],state["dispatch"],transport,digest))
  c.execute("COMMIT")
 except Exception:
  c.execute("ROLLBACK");raise
 dest=ROOT/"hb2-latest.json"
 tmp=dest.with_suffix(".new")
 tmp.write_text(body+"\n")
 tmp.replace(dest)
 print(json.dumps({"benchmark":ID,"timestamp":state["timestamp_utc"],"transport":transport,
 "factory":state["factory"],"source_tests":state["worker_source_tests"],
 "production_features_accepted":0,"receipt_sha256":digest}))
if __name__=="__main__":main()
