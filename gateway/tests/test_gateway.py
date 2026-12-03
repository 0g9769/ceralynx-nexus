
from __future__ import annotations

import contextlib
import copy
import http.client
import json
import os
import sqlite3
import tempfile
import threading
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from http.server import ThreadingHTTPServer
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from nexus_gateway import GateError, Handler, WorkspaceStore, ServiceContext, digest, validate_state, validate_operator, validate_fabric_message, validate_handover, validate_review, ALLOWED_ASSETS

SEED=json.loads((ROOT/'assets/seed.json').read_text())

def example(rev=1):
    d=copy.deepcopy(SEED)
    d.update(revision=rev,createdAt='2026-11-18T05:00:00Z',updatedAt='2026-11-18T05:05:00Z',siteRecords=d.pop('sites'),objectives=[],plans=[],decisions=[],events=[],snapshots=[{'id':'capture-1','collectedAt':'2026-11-18T05:23:48Z','observations':d['observations']}],settings={'density':'comfortable'},migration={'sites':'source-review-required'})
    return d

class GatewayStateTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.store=WorkspaceStore(Path(self.tmp.name)/'db.sqlite3')
    def tearDown(self):self.tmp.cleanup()
    def test_fixture_admits_real_grounded_seed(self):
        self.assertEqual(validate_state(example())['revision'],1)
    def test_write_and_read_roundtrip(self):
        receipt=self.store.put(example(1),0)
        self.assertEqual(receipt['revision'],1)
        self.assertEqual(self.store.read()['sha256'],digest(example(1)))
    def test_cas_blocks_conflicting_writer(self):
        self.store.put(example(1),0)
        with self.assertRaisesRegex(GateError,'REVISION_CONFLICT'):self.store.put(example(2),0)
    def test_replay_cannot_skip_version(self):
        with self.assertRaisesRegex(GateError,'advance exactly one'):self.store.put(example(5),0)
    def test_append_two_revisions(self):
        self.store.put(example(1),0)
        second=example(2)
        second['objectives'].append({'id':'M-001','title':'Demo','status':'planned'})
        receipt=self.store.put(second,1)
        self.assertEqual(receipt['revision'],2)
        self.assertEqual(self.store.verify()['events'],2)
    def test_tamper_workspace_detection(self):
        self.store.put(example(1),0)
        with contextlib.closing(sqlite3.connect(self.store.path)) as c:c.execute("UPDATE workspaces SET body=? WHERE id='local-operator'",('{"schema":"bad"}',));c.commit()
        self.assertEqual(self.store.verify()['integrity'],'FAIL')
    def test_tamper_event_detection(self):
        self.store.put(example(1),0)
        with contextlib.closing(sqlite3.connect(self.store.path)) as c:c.execute("UPDATE local_events SET event_hash=?",('0'*64,));c.commit()
        self.assertEqual(self.store.verify()['integrity'],'FAIL')
    def test_deleted_event_history_is_not_a_clean_workspace(self):
        self.store.put(example(1), 0)
        with contextlib.closing(sqlite3.connect(self.store.path)) as db:
            db.execute("DELETE FROM local_events")
            db.commit()
        self.assertEqual(self.store.verify()["integrity"], "FAIL")

    def test_orphaned_events_fail_integrity(self):
        self.store.put(example(1), 0)
        with contextlib.closing(sqlite3.connect(self.store.path)) as db:
            db.execute("DELETE FROM workspaces")
            db.commit()
        self.assertEqual(self.store.verify()["integrity"], "FAIL")

    def test_deleted_first_event_fails_revision_continuity(self):
        self.store.put(example(1), 0)
        self.store.put(example(2), 1)
        with contextlib.closing(sqlite3.connect(self.store.path)) as db:
            db.execute("DELETE FROM local_events WHERE revision=1")
            db.commit()
        self.assertEqual(self.store.verify()["integrity"], "FAIL")

    def test_reject_paid_policy(self):
        d=example();d['policy']='BILLABLE'
        with self.assertRaises(GateError):validate_state(d)
    def test_reject_forged_independent_verification(self):
        d=example();d['objectives']=[{'id':'m','verified':True}]
        with self.assertRaisesRegex(GateError,'independent'):validate_state(d)
    def test_reject_forged_dispatch(self):
        d=example();d['plans']=[{'dispatchAuthorized':True}]
        with self.assertRaisesRegex(GateError,'authority'):validate_state(d)
    def test_reject_production_stage(self):
        d=example();d['siteRecords'][0]['stage']='retired'
        with self.assertRaisesRegex(GateError,'transition'):validate_state(d)
    def test_reject_secret_field(self):
        d=example();d['plans']=[{'password':'abc'}]
        with self.assertRaisesRegex(GateError,'Credentials'):validate_state(d)
    def test_reject_large_text(self):
        d=example();d['plans']=[{'name':'x'*20001}]
        with self.assertRaisesRegex(GateError,'exceeds bound'):validate_state(d)
    def test_no_write_if_bad_revision(self):
        with self.assertRaisesRegex(GateError,'exactly one'):self.store.put(example(2),0)
        self.assertIsNone(self.store.read())
    def test_deterministic_hash(self):
        d=example();x=dict(reversed(list(d.items())))
        self.assertEqual(digest(d),digest(x))
    def test_empty_state_integrity(self):
        self.assertEqual(self.store.verify(),{'integrity':'PASS','events':0,'revision':0})

class GatewayHttpTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp=tempfile.TemporaryDirectory()
        cls.token='T'*48
        ctx=ServiceContext(ROOT,cls.token,WorkspaceStore(Path(cls.tmp.name)/'db.sqlite3'))
        class Bound(Handler):pass
        Bound.ctx=ctx
        cls.service=ThreadingHTTPServer(('127.0.0.1',0),Bound)
        cls.thread=threading.Thread(target=cls.service.serve_forever,daemon=True)
        cls.thread.start()
    @classmethod
    def tearDownClass(cls):
        cls.service.shutdown();cls.service.server_close();cls.tmp.cleanup()
    def http(self,method,path,body=None,headers=None):
        conn=http.client.HTTPConnection('127.0.0.1',self.service.server_port,timeout=30)
        hdr={'Authorization':'Bearer '+self.token,'Accept':'application/json'}
        hdr.update(headers or {})
        conn.request(method,path,body=body,headers=hdr)
        res=conn.getresponse();data=res.read();conn.close()
        try:return res.status,json.loads(data)
        except ValueError:return res.status,data
    def test_unauthorized_health(self):
        code,res=self.http('GET','/api/v1/health',headers={'Authorization':'Bearer wrong'})
        self.assertEqual(code,401)
    def test_healthy_is_not_dispatch(self):
        code,res=self.http('GET','/api/v1/health')
        self.assertEqual(code,200)
        self.assertFalse(res['dispatchAuthorized'])
    def test_untrusted_origin_denied(self):
        code,res=self.http('GET','/api/v1/health',headers={'Origin':'https://evil.example'})
        self.assertEqual(code,403)
    def test_same_origin_allowed(self):
        code,res=self.http('GET','/api/v1/health',headers={'Origin':f'http://127.0.0.1:{self.service.server_port}'})
        self.assertEqual(code,200)
    def test_static_html_served_without_auth(self):
        conn=http.client.HTTPConnection('127.0.0.1',self.service.server_port,timeout=30)
        conn.request('GET','/index.html')
        res=conn.getresponse();body=res.read();conn.close()
        self.assertEqual(res.status,200)
        self.assertIn(b'KERNEL+',body)
    def test_site_parity_script_is_accessible_to_local_gateway(self):
        code, result=self.http('GET','/assets/site_parity.js')
        self.assertEqual(code,200)
        self.assertIn(b'KERNEL_SITE_PARITY',result)

    def test_asset_traversal_denied(self):
        code,res=self.http('GET','/../../etc/passwd')
        self.assertEqual(code,404)
    def test_unknown_api_denied(self):
        code,res=self.http('GET','/api/v1/dispatch')
        self.assertEqual(code,404)
    def test_missing_revision_rejected(self):
        body=json.dumps(example(1))
        code,res=self.http('PUT','/api/v1/workspace',body,{'Content-Type':'application/json'})
        self.assertEqual(code,422)
    def test_put_workspace_get_readback(self):
        state=example(1)
        code,res=self.http('PUT','/api/v1/workspace',json.dumps(state),{'If-Match':'0','Content-Type':'application/json'})
        self.assertEqual(code,200,res)
        self.assertFalse(res['dispatchAuthorized'])
        code,res=self.http('GET','/api/v1/workspace')
        self.assertEqual(code,200)
        self.assertEqual(res['workspace']['policy'],'ZERO_SPEND')
    def test_stale_writer_conflict(self):
        state=example(1)
        code,res=self.http('PUT','/api/v1/workspace',json.dumps(state),{'If-Match':'0','Content-Type':'application/json'})
        self.assertEqual(code,409)
        self.assertIn('REVISION_CONFLICT',res['error'])
    def test_audit_exposes_no_token(self):
        code,res=self.http('GET','/api/v1/events')
        self.assertEqual(code,200)
        self.assertNotIn(self.token,json.dumps(res))
    def test_local_repo_missing_returns_non_authoritative_503(self):
        code,res=self.http('GET','/api/v1/source-head')
        self.assertEqual(code,503)
        self.assertFalse(res['dispatchAuthorized'])
    def test_tampered_workspace_health_fails_closed(self):
        self.service.RequestHandlerClass.ctx.store.put(example(1), 0) if self.service.RequestHandlerClass.ctx.store.read() is None else None
        with contextlib.closing(sqlite3.connect(self.service.RequestHandlerClass.ctx.store.path)) as db:
            db.execute("DELETE FROM local_events")
            db.commit()
        code, body = self.http('GET', '/api/v1/health')
        self.assertEqual(code, 503)
        self.assertEqual(body['store']['integrity'], 'FAIL')
        code, body = self.http('PUT', '/api/v1/workspace', json.dumps(example(2)),
                               {'If-Match':'1', 'Content-Type':'application/json'})
        self.assertEqual(code, 409)
        self.assertIn('integrity', body['error'])

    def test_no_account_actions(self):
        self.assertFalse(any('dispatch' in p or 'billing' in p or 'payment' in p for p in ALLOWED_ASSETS))

def worker_payload(worker_id="worker-1", mem=2048):
    return {"id": worker_id, "lane": "workspace", "host": "DESKTOP-3TVBVAN",
            "pid": 21044, "status": "IDLE", "capabilities": ["fieldos"],
            "available_memory_mb": mem}


class GatewayDispatchStateTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = WorkspaceStore(Path(self.tmp.name) / 'db.sqlite3')
    def tearDown(self): self.tmp.cleanup()
    def test_register_and_list_workers(self):
        worker = self.store.register_worker(worker_payload())
        self.assertEqual(worker["id"], "worker-1")
        self.assertEqual(worker["available_memory_mb"], 2048)
        self.assertEqual([w["id"] for w in self.store.list_workers()], ["worker-1"])
    def test_register_rejects_bad_payload(self):
        bad = worker_payload(); bad["available_memory_mb"] = -1
        with self.assertRaises(GateError): self.store.register_worker(bad)
        bad = worker_payload(); bad["id"] = "bad id!"
        with self.assertRaises(GateError): self.store.register_worker(bad)
        bad = worker_payload(); bad["status"] = "FLYING"
        with self.assertRaises(GateError): self.store.register_worker(bad)
    def test_heartbeat_unknown_returns_none(self):
        self.assertIsNone(self.store.heartbeat_worker("ghost", 512))
    def test_heartbeat_updates_memory_and_freshness(self):
        self.store.register_worker(worker_payload())
        worker = self.store.heartbeat_worker("worker-1", 4096, "BUSY")
        self.assertEqual(worker["available_memory_mb"], 4096)
        self.assertEqual(worker["status"], "BUSY")

        self.assertEqual(len(self.store.eligible_workers()), 1)
    def test_stale_worker_is_ineligible(self):
        self.store.register_worker(worker_payload())
        stale = (datetime.now(timezone.utc) - timedelta(hours=3)).isoformat()
        with contextlib.closing(sqlite3.connect(self.store.path)) as db:
            db.execute("UPDATE dispatch_workers SET last_seen=?", (stale,)); db.commit()
        self.assertEqual(self.store.eligible_workers(), [])
    def test_sync_jobs_from_runtime_and_ready(self):
        runtime = Path(self.tmp.name) / 'runtime.sqlite3'
        with contextlib.closing(sqlite3.connect(runtime)) as db:
            db.execute("CREATE TABLE commercial_jobs(job_id TEXT PRIMARY KEY, gate TEXT, handler TEXT, priority INTEGER, deps TEXT, status TEXT, attempts INTEGER, result_sha TEXT, error TEXT, lease_until REAL, owner TEXT, updated TEXT)")
            db.execute("INSERT INTO commercial_jobs VALUES('a-job','G3','packs',1,'[]','ACCEPTED',1,'sha',NULL,NULL,NULL,'2026-12-01T00:00:00+00:00')")
            db.execute("INSERT INTO commercial_jobs VALUES('b-job','G3','fixtures',2,'[\"a-job\"]','READY',0,NULL,NULL,NULL,NULL,'2026-12-01T00:00:00+00:00')")
            db.commit()
        result = self.store.sync_jobs_from_runtime(runtime)
        self.assertEqual(result, {"synced": 2, "skipped": 0})
        self.assertEqual([j["job_id"] for j in self.store.ready_jobs()], ["b-job"])
    def test_sync_never_clobbers_running_row(self):
        runtime = Path(self.tmp.name) / 'runtime.sqlite3'
        with contextlib.closing(sqlite3.connect(runtime)) as db:
            db.execute("CREATE TABLE commercial_jobs(job_id TEXT PRIMARY KEY, gate TEXT, handler TEXT, priority INTEGER, deps TEXT, status TEXT, attempts INTEGER, result_sha TEXT, error TEXT, lease_until REAL, owner TEXT, updated TEXT)")
            db.execute("INSERT INTO commercial_jobs VALUES('a-job','G3','packs',1,'[]','READY',0,NULL,NULL,NULL,NULL,'2026-12-01T00:00:00+00:00')")
            db.commit()
        with contextlib.closing(sqlite3.connect(self.store.path)) as db:
            db.execute("INSERT INTO dispatch_jobs(job_id,gate,handler,priority,deps,status,attempts,result_sha,error,lease_until,owner,source,updated) VALUES('a-job','G3','packs',1,'[]','RUNNING',1,NULL,NULL,9999999999,'owner-1','gateway','2026-12-01T00:00:00+00:00')")
            db.commit()
        result = self.store.sync_jobs_from_runtime(runtime)
        self.assertEqual(result, {"synced": 0, "skipped": 1})
        job = self.store.list_jobs()[0]
        self.assertEqual(job["status"], "RUNNING")
        self.assertEqual(job["owner"], "owner-1")
    def test_dispatch_state_blockers_without_worker_or_job(self):
        from nexus_gateway import dispatch_state
        state = dispatch_state(self.store)
        self.assertFalse(state["dispatchAuthorized"])
        self.assertIn("NO_ELIGIBLE_WORKER", state["blockers"])
        self.assertIn("NO_READY_JOB", state["blockers"])
        self.store.register_worker(worker_payload())
        state = dispatch_state(self.store)
        self.assertNotIn("NO_ELIGIBLE_WORKER", state["blockers"])
        self.assertIn("NO_READY_JOB", state["blockers"])
    def test_requeue_accepted_row_clears_fields(self):
        with contextlib.closing(sqlite3.connect(self.store.path)) as db:
            db.execute("INSERT INTO dispatch_jobs(job_id,gate,handler,priority,deps,status,attempts,result_sha,error,lease_until,owner,source,updated) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                       ("r-job", "G3", "packs", 1, "[]", "ACCEPTED", 1, "c" * 64, "old error", 9999999999.0, "owner-1", "gateway", "2026-12-01T00:00:00+00:00"))
            db.commit()
        job = self.store.requeue_job("r-job")
        self.assertEqual(job["status"], "READY")
        self.assertIsNone(job["lease_until"])
        self.assertIsNone(job["owner"])
        self.assertIsNone(job["result_sha"])
        self.assertIsNone(job["error"])
        self.assertEqual(job["source"], "gateway")
        self.assertEqual(self.store.verify_dispatch(), {"integrity": "PASS", "events": 1})
        with contextlib.closing(sqlite3.connect(self.store.path)) as db:
            row = db.execute("SELECT action FROM dispatch_events WHERE job_id='r-job'").fetchone()
        self.assertEqual(row[0], "requeued")
    def test_requeue_running_row_raises(self):
        with contextlib.closing(sqlite3.connect(self.store.path)) as db:
            db.execute("INSERT INTO dispatch_jobs(job_id,gate,handler,priority,deps,status,attempts,result_sha,error,lease_until,owner,source,updated) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                       ("r-job", "G3", "packs", 1, "[]", "RUNNING", 1, None, None, 9999999999.0, "owner-1", "gateway", "2026-12-01T00:00:00+00:00"))
            db.commit()
        with self.assertRaises(GateError):
            self.store.requeue_job("r-job")
    def test_requeue_unknown_returns_none(self):
        self.assertIsNone(self.store.requeue_job("ghost"))


def operator_payload(operator_id="brogan-01"):
    return {"id": operator_id, "display_name": "Brogan", "role": "local-systems-operator",
            "kind": "local-agent", "capabilities": ["rdc-execution", "verification"],
            "status": "online", "detail": {"note": "test operator"}}


class GatewayFabricStateTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = WorkspaceStore(Path(self.tmp.name) / 'db.sqlite3')
    def tearDown(self): self.tmp.cleanup()
    def test_register_and_list_operators(self):
        operator = self.store.register_operator(operator_payload())
        self.assertEqual(operator["id"], "brogan-01")
        self.assertEqual(operator["capabilities"], ["rdc-execution", "verification"])
        self.assertEqual([o["id"] for o in self.store.list_operators()], ["brogan-01"])
    def test_register_rejects_bad_operator(self):
        bad = operator_payload(); bad["id"] = "bad id!"
        with self.assertRaises(GateError): self.store.register_operator(bad)
        bad = operator_payload(); bad["status"] = "FLYING"
        with self.assertRaises(GateError): self.store.register_operator(bad)
        bad = operator_payload(); bad["capabilities"] = ["x"] * 101
        with self.assertRaises(GateError): self.store.register_operator(bad)
        bad = operator_payload(); bad["detail"] = {"password": "abc"}
        with self.assertRaises(GateError): self.store.register_operator(bad)
    def test_heartbeat_unknown_returns_none(self):
        self.assertIsNone(self.store.operator_heartbeat("ghost"))
    def test_heartbeat_updates_status_and_freshness(self):
        self.store.register_operator(operator_payload())
        operator = self.store.operator_heartbeat("brogan-01", "offline")
        self.assertEqual(operator["status"], "offline")
        self.assertTrue(self.store.operator_presence()[0]["fresh"])
    def test_stale_operator_is_not_fresh(self):
        self.store.register_operator(operator_payload())
        stale = (datetime.now(timezone.utc) - timedelta(hours=3)).isoformat()
        with contextlib.closing(sqlite3.connect(self.store.path)) as db:
            db.execute("UPDATE fabric_operators SET last_seen=?", (stale,)); db.commit()
        self.assertFalse(self.store.operator_presence()[0]["fresh"])
    def test_send_message_roundtrip_and_ledger_verify(self):
        self.store.register_operator(operator_payload("brogan-01"))
        self.store.register_operator(operator_payload("chatgpt-01"))
        message = self.store.send_fabric_message({"kind": "note", "sender": "brogan-01", "recipient": "chatgpt-01", "subject": "hello", "body": {"text": "hi"}})
        self.assertEqual(message["kind"], "note")
        self.assertEqual(message["status"], "delivered")
        self.assertEqual([m["message_id"] for m in self.store.list_fabric_messages()], [message["message_id"]])
        self.assertEqual([m["message_id"] for m in self.store.list_fabric_messages(kind="handover")], [])
        self.assertEqual(self.store.verify_fabric(), {"integrity": "PASS", "events": 1})
    def test_send_message_rejects_bad_kind(self):
        self.store.register_operator(operator_payload())
        with self.assertRaises(GateError):
            self.store.send_fabric_message({"kind": "teleport", "sender": "brogan-01", "recipient": "nexus", "body": {}})
    def test_send_message_rejects_unknown_actor(self):
        self.store.register_operator(operator_payload())
        self.assertIsNone(self.store.send_fabric_message({"kind": "note", "sender": "brogan-01", "recipient": "ghost", "body": {}}))
    def test_send_message_rejects_credential_key(self):
        self.store.register_operator(operator_payload())
        with self.assertRaises(GateError):
            self.store.send_fabric_message({"kind": "note", "sender": "brogan-01", "recipient": "nexus", "body": {"password": "x"}})
    def test_tamper_message_detection(self):
        self.store.register_operator(operator_payload())
        self.store.send_fabric_message({"kind": "note", "sender": "brogan-01", "recipient": "nexus", "body": {}})
        with contextlib.closing(sqlite3.connect(self.store.path)) as db:
            db.execute("UPDATE fabric_messages SET event_hash=?", ('0' * 64,)); db.commit()
        self.assertEqual(self.store.verify_fabric()["integrity"], "FAIL")
    def test_handover_create_get_and_ledger(self):
        self.store.register_operator(operator_payload("brogan-01"))
        handover = self.store.create_handover({"sender": "brogan-01", "recipient": "nexus", "context": "kof-001", "summary": "Fleet status report", "open_items": ["S21 unreachable"], "evidence_refs": ["fabric:ledger:1"], "body": {"devices": 5}})
        self.assertEqual(handover["status"], "open")
        self.assertEqual(handover["open_items"], ["S21 unreachable"])
        self.assertEqual(self.store.get_handover(handover["handover_id"])["summary"], "Fleet status report")
        self.assertEqual(len(self.store.list_handovers(status="open")), 1)
        self.assertEqual(self.store.verify_fabric(), {"integrity": "PASS", "events": 1})
        self.assertEqual(self.store.list_fabric_messages(kind="handover")[0]["body"]["handover_id"], handover["handover_id"])
    def test_handover_rejects_unknown_actor(self):
        self.store.register_operator(operator_payload())
        self.assertIsNone(self.store.create_handover({"sender": "brogan-01", "recipient": "ghost", "summary": "x"}))
    def test_review_create_resolve_and_ledger(self):
        self.store.register_operator(operator_payload("brogan-01"))
        self.store.register_operator(operator_payload("chatgpt-01"))
        review = self.store.create_review({"requester": "brogan-01", "reviewer": "chatgpt-01", "subject": "Review the Fabric", "detail": "Is the ledger sound?"})
        self.assertEqual(review["status"], "open")
        resolved = self.store.resolve_review(review["review_id"], "Ledger is sound.")
        self.assertEqual(resolved["status"], "closed")
        self.assertEqual(resolved["resolution"], "Ledger is sound.")
        self.assertEqual(self.store.list_reviews(status="open"), [])
        self.assertEqual(self.store.verify_fabric(), {"integrity": "PASS", "events": 2})
    def test_resolve_closed_review_raises(self):
        self.store.register_operator(operator_payload("brogan-01"))
        self.store.register_operator(operator_payload("chatgpt-01"))
        review = self.store.create_review({"requester": "brogan-01", "reviewer": "chatgpt-01", "subject": "s", "detail": "d"})
        self.store.resolve_review(review["review_id"], "done")
        with self.assertRaises(GateError):
            self.store.resolve_review(review["review_id"], "again")
    def test_fabric_ledger_counts(self):
        self.store.register_operator(operator_payload("brogan-01"))
        self.store.send_fabric_message({"kind": "note", "sender": "brogan-01", "recipient": "nexus", "body": {}})
        ledger = self.store.fabric_ledger()
        self.assertEqual(ledger["operators"], 1)
        self.assertEqual(ledger["messages"], 1)
        self.assertEqual(ledger["verification"], {"integrity": "PASS", "events": 1})


class GatewayWorkerHttpTests(GatewayHttpTests):
    def test_register_worker_roundtrip(self):
        code, res = self.http('POST', '/api/v1/workers/register', json.dumps(worker_payload("http-worker-1")), {'Content-Type': 'application/json'})
        self.assertEqual(code, 200, res)
        self.assertTrue(res["registered"])
        self.assertEqual(res["worker"]["id"], "http-worker-1")
        code, res = self.http('GET', '/api/v1/workers')
        self.assertEqual(code, 200)
        self.assertIn("http-worker-1", [w["id"] for w in res["workers"]])
    def test_register_worker_rejects_bad_memory(self):
        bad = worker_payload("http-worker-bad", -5)
        code, res = self.http('POST', '/api/v1/workers/register', json.dumps(bad), {'Content-Type': 'application/json'})
        self.assertEqual(code, 422)
    def test_heartbeat_unknown_worker_404(self):
        code, res = self.http('POST', '/api/v1/workers/heartbeat', json.dumps({"id": "ghost", "available_memory_mb": 512}), {'Content-Type': 'application/json'})
        self.assertEqual(code, 404)
    def test_heartbeat_roundtrip(self):
        self.http('POST', '/api/v1/workers/register', json.dumps(worker_payload("http-worker-2", 1024)), {'Content-Type': 'application/json'})
        code, res = self.http('POST', '/api/v1/workers/heartbeat', json.dumps({"id": "http-worker-2", "available_memory_mb": 3072, "status": "IDLE"}), {'Content-Type': 'application/json'})
        self.assertEqual(code, 200, res)
        self.assertTrue(res["heartbeat"])
        self.assertEqual(res["worker"]["available_memory_mb"], 3072)
    def test_jobs_list_empty_without_runtime(self):
        code, res = self.http('GET', '/api/v1/jobs')
        self.assertEqual(code, 200)
        self.assertEqual(res["jobs"], [])


class GatewayDispatchHttpTests(unittest.TestCase):
    """Dispatch plane against a scratch runtime DB; tests run in order."""
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.token = 'T' * 48
        runtime = Path(cls.tmp.name) / 'runtime.sqlite3'
        with contextlib.closing(sqlite3.connect(runtime)) as db:
            db.execute("CREATE TABLE commercial_jobs(job_id TEXT PRIMARY KEY, gate TEXT, handler TEXT, priority INTEGER, deps TEXT, status TEXT, attempts INTEGER, result_sha TEXT, error TEXT, lease_until REAL, owner TEXT, updated TEXT)")
            db.execute("INSERT INTO commercial_jobs VALUES('dep-job','G3','packs',1,'[]','ACCEPTED',1,'sha-dep',NULL,NULL,NULL,'2026-12-01T00:00:00+00:00')")
            db.execute("INSERT INTO commercial_jobs VALUES('ready-a','G3','fixtures',2,'[\"dep-job\"]','READY',0,NULL,NULL,NULL,NULL,'2026-12-01T00:00:00+00:00')")
            db.execute("INSERT INTO commercial_jobs VALUES('ready-b','G3','packs',3,'[]','READY',0,NULL,NULL,NULL,NULL,'2026-12-01T00:00:00+00:00')")
            db.commit()
        ctx = ServiceContext(ROOT, cls.token, WorkspaceStore(Path(cls.tmp.name) / 'db.sqlite3'), runtime_db=runtime)
        ctx.store.register_worker(worker_payload("mem-low", 512))
        ctx.store.register_worker(worker_payload("mem-high", 4096))
        class Bound(Handler): pass
        Bound.ctx = ctx
        cls.service = ThreadingHTTPServer(('127.0.0.1', 0), Bound)
        cls.thread = threading.Thread(target=cls.service.serve_forever, daemon=True)
        cls.thread.start()
    @classmethod
    def tearDownClass(cls):
        cls.service.shutdown(); cls.service.server_close(); cls.tmp.cleanup()
    def http(self, method, path, body=None, headers=None):
        conn = http.client.HTTPConnection('127.0.0.1', self.service.server_port, timeout=30)
        hdr = {'Authorization': 'Bearer ' + self.token, 'Accept': 'application/json'}
        hdr.update(headers or {})
        conn.request(method, path, body=body, headers=hdr)
        res = conn.getresponse(); data = res.read(); conn.close()
        try: return res.status, json.loads(data)
        except ValueError: return res.status, data
    def test_01_health_computed_true_with_worker_and_ready_jobs(self):
        code, res = self.http('GET', '/api/v1/health')
        self.assertEqual(code, 200)
        self.assertTrue(res['dispatchAuthorized'])
        self.assertEqual(res['dispatch']['blockers'], [])
        self.assertEqual(res['dispatch']['eligibleWorkers'], 2)
        self.assertEqual(res['dispatch']['readyJobs'], 2)
    def test_02_dispatch_prefers_most_memory(self):
        code, res = self.http('POST', '/api/v1/jobs/ready-a/dispatch', '{}', {'Content-Type': 'application/json'})
        self.assertEqual(code, 200, res)
        self.assertTrue(res['dispatched'])
        self.assertEqual(res['job']['status'], 'RUNNING')
        self.assertEqual(res['job']['owner'], 'mem-high')
        lease_until = res['job']['lease_until']
        self.assertIsNotNone(lease_until)
        # 30-minute lease: must cover the worker's 900s loop cadence plus execution.
        self.assertAlmostEqual(lease_until, datetime.now(timezone.utc).timestamp() + 1800, delta=120)
    def test_03_claim_next_by_named_worker(self):
        code, res = self.http('GET', '/api/v1/jobs/next?worker_id=mem-low')
        self.assertEqual(code, 200, res)
        self.assertEqual(res['status'], 'claimed')
        self.assertEqual(res['job']['job_id'], 'ready-b')
        self.assertEqual(res['job']['owner'], 'mem-low')
    def test_04_receipt_accepted(self):
        code, res = self.http('POST', '/api/v1/jobs/ready-b/receipt', json.dumps({"result_sha": "a" * 64, "status": "ACCEPTED", "evidence": {"artifact": "x"}, "owner": "mem-low"}), {'Content-Type': 'application/json'})
        self.assertEqual(code, 200, res)
        self.assertTrue(res['receipt'])
        self.assertEqual(res['job']['status'], 'ACCEPTED')
        self.assertEqual(res['job']['result_sha'], 'a' * 64)
    def test_05_receipt_rejects_bad_sha(self):
        code, res = self.http('POST', '/api/v1/jobs/ready-a/receipt', json.dumps({"result_sha": "xyz", "status": "ACCEPTED"}), {'Content-Type': 'application/json'})
        self.assertEqual(code, 409)
    def test_06_receipt_rejects_wrong_owner(self):
        code, res = self.http('POST', '/api/v1/jobs/ready-a/receipt', json.dumps({"result_sha": "b" * 64, "status": "ACCEPTED", "owner": "mem-low"}), {'Content-Type': 'application/json'})
        self.assertEqual(code, 409)
    def test_07_dispatch_rejects_not_ready(self):
        code, res = self.http('POST', '/api/v1/jobs/ready-a/dispatch', '{}', {'Content-Type': 'application/json'})
        self.assertEqual(code, 409)
    def test_08_next_idle_when_nothing_ready(self):
        code, res = self.http('GET', '/api/v1/jobs/next?worker_id=mem-low')
        self.assertEqual(code, 200, res)
        self.assertEqual(res['status'], 'idle')
        self.assertIsNone(res['job'])
    def test_09_dispatch_unknown_job(self):
        code, res = self.http('POST', '/api/v1/jobs/nope/dispatch', '{}', {'Content-Type': 'application/json'})
        self.assertEqual(code, 409)
    def test_10_forged_dispatch_still_rejected(self):
        state = example(1)
        state['plans'] = [{'dispatchAuthorized': True}]
        code, res = self.http('PUT', '/api/v1/workspace', json.dumps(state), {'If-Match': '0', 'Content-Type': 'application/json'})
        self.assertEqual(code, 422)
    def test_11_health_false_when_no_ready_jobs(self):
        code, res = self.http('GET', '/api/v1/health')
        self.assertEqual(code, 200)
        self.assertFalse(res['dispatchAuthorized'])
        self.assertIn('NO_READY_JOB', res['dispatch']['blockers'])
    def test_12_requeue_accepted_row_works(self):
        code, res = self.http('POST', '/api/v1/jobs/ready-b/requeue', '{}', {'Content-Type': 'application/json'})
        self.assertEqual(code, 200, res)
        self.assertTrue(res['requeued'])
        self.assertEqual(res['job']['status'], 'READY')
        self.assertIsNone(res['job']['lease_until'])
        self.assertIsNone(res['job']['owner'])
        self.assertIsNone(res['job']['result_sha'])
        self.assertIsNone(res['job']['error'])
        store = self.service.RequestHandlerClass.ctx.store
        self.assertEqual(store.verify_dispatch()['integrity'], 'PASS')
        with contextlib.closing(sqlite3.connect(store.path)) as db:
            row = db.execute("SELECT action FROM dispatch_events WHERE job_id='ready-b' AND action='requeued'").fetchone()
        self.assertIsNotNone(row)
    def test_13_requeue_running_row_409(self):
        code, res = self.http('POST', '/api/v1/jobs/ready-a/requeue', '{}', {'Content-Type': 'application/json'})
        self.assertEqual(code, 409)
    def test_14_requeue_unknown_job_404(self):
        code, res = self.http('POST', '/api/v1/jobs/nope/requeue', '{}', {'Content-Type': 'application/json'})
        self.assertEqual(code, 404)
    def test_15_requeue_wrong_bearer_401(self):
        code, res = self.http('POST', '/api/v1/jobs/ready-b/requeue', '{}', {'Content-Type': 'application/json', 'Authorization': 'Bearer wrong-token'})
        self.assertEqual(code, 401)


class GatewayFabricHttpTests(GatewayHttpTests):
    def test_fabric_register_roundtrip(self):
        code, res = self.http('POST', '/api/v1/fabric/operators/register', json.dumps(operator_payload("http-op-1")), {'Content-Type': 'application/json'})
        self.assertEqual(code, 200, res)
        self.assertTrue(res["registered"])
        code, res = self.http('GET', '/api/v1/fabric/operators')
        self.assertEqual(code, 200)
        self.assertIn("http-op-1", [o["id"] for o in res["operators"]])
        op = next(o for o in res["operators"] if o["id"] == "http-op-1")
        self.assertTrue(op["fresh"])
    def test_fabric_register_rejects_bad_status(self):
        bad = operator_payload("http-op-bad"); bad["status"] = "FLYING"
        code, res = self.http('POST', '/api/v1/fabric/operators/register', json.dumps(bad), {'Content-Type': 'application/json'})
        self.assertEqual(code, 422)
    def test_fabric_heartbeat_unknown_404(self):
        code, res = self.http('POST', '/api/v1/fabric/operators/heartbeat', json.dumps({"id": "ghost", "status": "online"}), {'Content-Type': 'application/json'})
        self.assertEqual(code, 404)
    def test_fabric_heartbeat_roundtrip(self):
        self.http('POST', '/api/v1/fabric/operators/register', json.dumps(operator_payload("http-op-2")), {'Content-Type': 'application/json'})
        code, res = self.http('POST', '/api/v1/fabric/operators/heartbeat', json.dumps({"id": "http-op-2", "status": "offline"}), {'Content-Type': 'application/json'})
        self.assertEqual(code, 200, res)
        self.assertTrue(res["heartbeat"])
        self.assertEqual(res["operator"]["status"], "offline")
    def test_fabric_message_send_and_list(self):
        self.http('POST', '/api/v1/fabric/operators/register', json.dumps(operator_payload("http-op-3")), {'Content-Type': 'application/json'})
        code, res = self.http('POST', '/api/v1/fabric/messages', json.dumps({"kind": "note", "sender": "http-op-3", "recipient": "nexus", "subject": "hi", "body": {"text": "hello"}}), {'Content-Type': 'application/json'})
        self.assertEqual(code, 200, res)
        self.assertTrue(res["sent"])
        code, res = self.http('GET', '/api/v1/fabric/messages?kind=note')
        self.assertEqual(code, 200)
        self.assertEqual(len(res["messages"]), 1)
        self.assertEqual(res["messages"][0]["subject"], "hi")
    def test_fabric_message_unknown_actor_404(self):
        self.http('POST', '/api/v1/fabric/operators/register', json.dumps(operator_payload("http-op-4")), {'Content-Type': 'application/json'})
        code, res = self.http('POST', '/api/v1/fabric/messages', json.dumps({"kind": "note", "sender": "http-op-4", "recipient": "ghost", "body": {}}), {'Content-Type': 'application/json'})
        self.assertEqual(code, 404)
    def test_fabric_handover_roundtrip(self):
        self.http('POST', '/api/v1/fabric/operators/register', json.dumps(operator_payload("http-op-5")), {'Content-Type': 'application/json'})
        code, res = self.http('POST', '/api/v1/fabric/handovers', json.dumps({"sender": "http-op-5", "recipient": "nexus", "context": "test", "summary": "Test handover", "open_items": [], "evidence_refs": [], "body": {}}), {'Content-Type': 'application/json'})
        self.assertEqual(code, 200, res)
        handover_id = res["handover"]["handover_id"]
        code, res = self.http('GET', f'/api/v1/fabric/handovers/{handover_id}')
        self.assertEqual(code, 200)
        self.assertEqual(res["handover"]["summary"], "Test handover")
        code, res = self.http('GET', '/api/v1/fabric/ledger')
        self.assertEqual(code, 200)
        self.assertEqual(res["handovers"], 1)
        self.assertEqual(res["verification"]["integrity"], "PASS")
    def test_fabric_review_roundtrip_and_resolve(self):
        self.http('POST', '/api/v1/fabric/operators/register', json.dumps(operator_payload("http-op-6")), {'Content-Type': 'application/json'})
        self.http('POST', '/api/v1/fabric/operators/register', json.dumps(operator_payload("http-op-7")), {'Content-Type': 'application/json'})
        code, res = self.http('POST', '/api/v1/fabric/reviews', json.dumps({"requester": "http-op-6", "reviewer": "http-op-7", "subject": "Please review", "detail": "Check this."}), {'Content-Type': 'application/json'})
        self.assertEqual(code, 200, res)
        review_id = res["review"]["review_id"]
        code, res = self.http('GET', '/api/v1/fabric/reviews?status=open')
        self.assertEqual(code, 200)
        self.assertEqual(len(res["reviews"]), 1)
        code, res = self.http('POST', f'/api/v1/fabric/reviews/{review_id}/resolve', json.dumps({"resolution": "Reviewed: fine."}), {'Content-Type': 'application/json'})
        self.assertEqual(code, 200, res)
        self.assertTrue(res["resolved"])
        self.assertEqual(res["review"]["status"], "closed")
        code, res = self.http('GET', '/api/v1/fabric/reviews?status=open')
        self.assertEqual(res["reviews"], [])
    def test_fabric_unauthorized_401(self):
        code, res = self.http('GET', '/api/v1/fabric/ledger', headers={'Authorization': 'Bearer wrong'})
        self.assertEqual(code, 401)


if __name__=='__main__':unittest.main()