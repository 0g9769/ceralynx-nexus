"""v1.2 cheap health probe tests: /api/v1/ping and the throttled runtime sync.

Proves the fix for the authenticated-health hang (2026-12-04):
- /ping answers with auth only and no store/runtime access.
- /health re-reads the factory runtime DB at most once a minute; between
  syncs the store's mirrored jobs are reused.
- /health response shape is unchanged from v1.1.
- /jobs and dispatch/claim still sync fresh (covered by test_gateway.py).
"""
from __future__ import annotations

import contextlib
import http.client
import json
import sqlite3
import tempfile
import threading
import time
import unittest
from pathlib import Path
from http.server import ThreadingHTTPServer
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from nexus_gateway import Handler, WorkspaceStore, ServiceContext, dispatch_state

RUNTIME_SCHEMA = ("CREATE TABLE commercial_jobs(job_id TEXT PRIMARY KEY, gate TEXT, "
                  "handler TEXT, priority INTEGER, deps TEXT, status TEXT, "
                  "attempts INTEGER, result_sha TEXT, error TEXT, lease_until REAL, "
                  "owner TEXT, updated TEXT)")


def make_runtime(path, rows):
    with contextlib.closing(sqlite3.connect(path)) as db:
        db.execute(RUNTIME_SCHEMA)
        for row in rows:
            db.execute("INSERT INTO commercial_jobs VALUES(?,?,?,?,?,?,?,?,?,?,?,?)", row)
        db.commit()


def job_row(job_id, status="READY", deps="[]", priority=1):
    return (job_id, "G3", "packs", priority, deps, status, 0, None, None, None, None,
            "2026-12-01T00:00:00+00:00")


def worker_payload(worker_id="worker-1", mem=2048):
    return {"id": worker_id, "lane": "workspace", "host": "DESKTOP-3TVBVAN",
            "pid": 21044, "status": "IDLE", "capabilities": ["fieldos"],
            "available_memory_mb": mem}


class ThrottledSyncTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = WorkspaceStore(Path(self.tmp.name) / "db.sqlite3")
        self.runtime = Path(self.tmp.name) / "runtime.sqlite3"
        make_runtime(self.runtime, [job_row("a-job", "ACCEPTED"),
                                    job_row("b-job", "READY", '["a-job"]')])

    def tearDown(self):
        self.tmp.cleanup()

    def test_first_sync_runs_and_second_is_throttled(self):
        result = self.store.sync_jobs_from_runtime_throttled(self.runtime)
        self.assertEqual(result, {"synced": 2, "skipped": 0})
        with contextlib.closing(sqlite3.connect(self.runtime)) as db:
            db.execute("INSERT INTO commercial_jobs VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                       job_row("c-job", "READY"))
            db.commit()
        result = self.store.sync_jobs_from_runtime_throttled(self.runtime)
        self.assertEqual(result, {"synced": 0, "skipped": 0})
        self.assertEqual([j["job_id"] for j in self.store.ready_jobs()], ["b-job"])

    def test_sync_runs_again_after_expiry(self):
        self.store.sync_jobs_from_runtime_throttled(self.runtime)
        with contextlib.closing(sqlite3.connect(self.runtime)) as db:
            db.execute("INSERT INTO commercial_jobs VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                       job_row("c-job", "READY"))
            db.commit()
        self.store._last_runtime_sync_at = 0.0  # force expiry (test-only)
        result = self.store.sync_jobs_from_runtime_throttled(self.runtime)
        self.assertEqual(result, {"synced": 3, "skipped": 0})
        self.assertEqual([j["job_id"] for j in self.store.ready_jobs()],
                         ["b-job", "c-job"])

    def test_none_runtime_is_a_noop(self):
        result = self.store.sync_jobs_from_runtime_throttled(None)
        self.assertEqual(result, {"synced": 0, "skipped": 0})
        self.assertEqual(self.store._last_runtime_sync_at, 0.0)

    def test_failed_sync_rearms_retry(self):
        bad = Path(self.tmp.name) / "bad.sqlite3"
        with contextlib.closing(sqlite3.connect(bad)) as db:
            db.execute("CREATE TABLE unrelated(x TEXT)")
            db.commit()
        with self.assertRaises(sqlite3.OperationalError):
            self.store.sync_jobs_from_runtime_throttled(bad)
        self.assertEqual(self.store._last_runtime_sync_at, 0.0)

    def test_dispatch_state_throttles_runtime(self):
        state = dispatch_state(self.store, self.runtime)
        self.assertEqual(state["readyJobs"], 1)
        with contextlib.closing(sqlite3.connect(self.runtime)) as db:
            db.execute("INSERT INTO commercial_jobs VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                       job_row("c-job", "READY"))
            db.commit()
        state = dispatch_state(self.store, self.runtime)
        self.assertEqual(state["readyJobs"], 1)  # still throttled
        self.store._last_runtime_sync_at = 0.0
        state = dispatch_state(self.store, self.runtime)
        self.assertEqual(state["readyJobs"], 2)


class HealthProbeHttpTests(unittest.TestCase):
    """HTTP-level: /ping cheap, /health shape unchanged, throttle via HTTP."""
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.token = "T" * 48
        cls.runtime = Path(cls.tmp.name) / "runtime.sqlite3"
        make_runtime(cls.runtime, [job_row("dep-job", "ACCEPTED"),
                                   job_row("ready-a", "READY", '["dep-job"]', 2),
                                   job_row("ready-b", "READY", "[]", 3)])
        ctx = ServiceContext(ROOT, cls.token,
                             WorkspaceStore(Path(cls.tmp.name) / "db.sqlite3"),
                             runtime_db=cls.runtime)
        ctx.store.register_worker(worker_payload("mem-high", 4096))
        cls.ctx = ctx

        class Bound(Handler):
            pass
        Bound.ctx = ctx
        cls.service = ThreadingHTTPServer(("127.0.0.1", 0), Bound)
        cls.thread = threading.Thread(target=cls.service.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.service.shutdown()
        cls.service.server_close()
        cls.tmp.cleanup()

    def http(self, method, path, body=None, headers=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.service.server_port, timeout=30)
        hdr = {"Authorization": "Bearer " + self.token, "Accept": "application/json"}
        hdr.update(headers or {})
        start = time.monotonic()
        conn.request(method, path, body=body, headers=hdr)
        res = conn.getresponse()
        data = res.read()
        conn.close()
        elapsed = time.monotonic() - start
        try:
            return res.status, json.loads(data), elapsed
        except ValueError:
            return res.status, data, elapsed

    def test_ping_unauth_401(self):
        code, res, _ = self.http("GET", "/api/v1/ping",
                                 headers={"Authorization": "Bearer wrong"})
        self.assertEqual(code, 401)

    def test_ping_auth_200_shape_and_fast(self):
        code, res, elapsed = self.http("GET", "/api/v1/ping")
        self.assertEqual(code, 200)
        self.assertEqual(res["status"], "ok")
        self.assertEqual(res["service"], "kernel-nexus-local")
        self.assertEqual(res["version"], "1.2")
        self.assertIsInstance(res["uptime_s"], (int, float))
        self.assertGreaterEqual(res["uptime_s"], 0)
        self.assertLess(elapsed, 1.0, f"/ping took {elapsed:.2f}s")

    def test_01_health_shape_unchanged(self):
        code, res, _ = self.http("GET", "/api/v1/health")
        self.assertEqual(code, 200)
        self.assertEqual(set(res.keys()),
                         {"status", "policy", "dispatchAuthorized",
                          "dispatch", "store", "fabric"})
        self.assertEqual(res["status"], "local-ready")
        self.assertEqual(res["policy"], "ZERO_SPEND")
        self.assertTrue(res["dispatchAuthorized"])
        self.assertEqual(set(res["dispatch"].keys()),
                         {"dispatchAuthorized", "blockers", "policy",
                          "eligibleWorkers", "readyJobs", "store"})
        self.assertEqual(res["dispatch"]["eligibleWorkers"], 1)
        self.assertEqual(res["dispatch"]["readyJobs"], 2)
        self.assertEqual(res["dispatch"]["blockers"], [])

    def test_02_health_rapid_calls_all_200(self):
        for _ in range(3):
            code, res, elapsed = self.http("GET", "/api/v1/health")
            self.assertEqual(code, 200)
            self.assertLess(elapsed, 5.0, f"/health took {elapsed:.2f}s")

    def test_03_health_sees_runtime_change_after_expiry(self):
        code, res, _ = self.http("GET", "/api/v1/health")
        self.assertEqual(res["dispatch"]["readyJobs"], 2)
        with contextlib.closing(sqlite3.connect(self.runtime)) as db:
            db.execute("INSERT INTO commercial_jobs VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                       job_row("ready-c", "READY"))
            db.commit()
        code, res, _ = self.http("GET", "/api/v1/health")
        self.assertEqual(res["dispatch"]["readyJobs"], 2)  # throttled
        self.ctx.store._last_runtime_sync_at = 0.0  # force expiry (test-only)
        code, res, _ = self.http("GET", "/api/v1/health")
        self.assertEqual(res["dispatch"]["readyJobs"], 3)


if __name__ == "__main__":
    unittest.main()
