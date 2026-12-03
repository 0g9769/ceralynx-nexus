"""Source-bound negative tests for KERNEL logical-fleet read-only Nexus adapter."""
from __future__ import annotations
from contextlib import closing
from datetime import datetime, timedelta, timezone
import hashlib
import http.client
import json
from pathlib import Path
import sqlite3
import sys
import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from nexus_gateway import Handler, WorkspaceStore, ServiceContext
from nexus_logical_projection import project_logical_fleet
from nexus_runtime_projection import RuntimeProjectionError


def fixture(path: Path) -> None:
    now = datetime.now(timezone.utc)
    old = now - timedelta(days=8)
    with closing(sqlite3.connect(path)) as db:
        db.executescript("""
        CREATE TABLE tasks(task_id TEXT,kind TEXT,lane TEXT,state TEXT,
                           finished_at TEXT,payload_json TEXT);
        CREATE TABLE workers(worker_id TEXT,lane TEXT,host TEXT,pid INTEGER,
                             status TEXT,last_seen TEXT,metadata TEXT);
        """)
        db.executemany("INSERT INTO tasks VALUES(?,?,?,?,?,?)", [
            ("t1", "SAFE_VERIFY", "general", "DONE", now.isoformat(), '{"secret":"NOT_FOR_UI"}'),
            ("t2", "SAFE_VERIFY", "verify", "FAILED", old.isoformat(), '{"password":"NOT_FOR_UI"}'),
        ])
        db.executemany("INSERT INTO workers VALUES(?,?,?,?,?,?,?)", [
            ("w-general", "general", "localhost", 999999, "IDLE", now.isoformat(), "{}"),
            ("w-verify", "verify", "localhost", 999998, "IDLE", old.isoformat(), "{}"),
        ])
        db.commit()


class LogicalProjectionTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.db = self.root / "logical.sqlite"
        fixture(self.db)
        self.sv = self.root / "services"
        (self.sv / "kernel-logical-worker-general").mkdir(parents=True)
        (self.sv / "kernel-logical-worker-verify").mkdir(parents=True)
        (self.sv / "kernel-logical-worker-verify" / "down").write_text("")

    def tearDown(self):
        self.temp.cleanup()

    def test_valid_source_freshness_owner_disable_and_read_only(self):
        previous = hashlib.sha256(self.db.read_bytes()).hexdigest()
        v = project_logical_fleet(self.db, "test-logical", self.sv)
        self.assertEqual(v["schema"], "kernel.nexus.logical-fleet-observation/v1")
        self.assertEqual(v["taskCounts"]["total"], 2)
        self.assertEqual(v["taskCounts"]["reportedStates"], {"DONE": 1, "FAILED": 1})
        self.assertEqual(v["workerCounts"]["recentHeartbeats"], 1)
        self.assertEqual(v["workerCounts"]["staleOrInvalidHeartbeats"], 1)
        self.assertEqual(v["workerCounts"]["ownerDisabledServices"], 1)
        self.assertEqual(v["sourceIntegrity"], "SQLITE_QUICK_CHECK_PASS_ONLY")
        self.assertFalse(v["sourceChainVerified"])
        self.assertFalse(v["independentlyVerified"])
        self.assertFalse(v["dispatchAuthorized"])
        self.assertFalse(v["nexusRegistryLinked"])
        self.assertEqual(previous, hashlib.sha256(self.db.read_bytes()).hexdigest())
        self.assertNotIn("NOT_FOR_UI", json.dumps(v))
        self.assertNotIn(str(self.db), json.dumps(v))
        by_lane = {worker["lane"]: worker for worker in v["workers"]}
        self.assertTrue(by_lane["general"]["heartbeatRecent"])
        self.assertFalse(by_lane["verify"]["heartbeatRecent"])
        self.assertTrue(by_lane["verify"]["serviceDisabledByOwnerSentinel"])
        self.assertFalse(by_lane["general"]["serviceDisabledByOwnerSentinel"])
        self.assertEqual(by_lane["general"]["localProcessMatchesWorkerArgs"], None)

    def test_source_schema_missing_denied(self):
        with closing(sqlite3.connect(self.db)) as db:
            db.execute("DROP TABLE tasks")
            db.commit()
        with self.assertRaisesRegex(RuntimeProjectionError, "schema missing"):
            project_logical_fleet(self.db)

    def test_symlink_source_denied(self):
        l = self.root / "shortcut.sqlite"
        l.symlink_to(self.db)
        with self.assertRaisesRegex(RuntimeProjectionError, "regular owner file"):
            project_logical_fleet(l)

    def test_oversized_freshness_policy_denied(self):
        with self.assertRaises(RuntimeProjectionError):
            project_logical_fleet(self.db, max_fresh_seconds=7200)

    def test_owner_locks_missing_is_unknown_not_enabled(self):
        v = project_logical_fleet(self.db)
        self.assertEqual({w["serviceDisabledByOwnerSentinel"] for w in v["workers"]}, {None})

    def test_sqlite_source_missing_denied(self):
        with self.assertRaises(RuntimeProjectionError):
            project_logical_fleet(self.root / "none.sqlite")


class LogicalHttpTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.root = Path(cls.temp.name)
        cls.db = cls.root / "fleet.sqlite"
        fixture(cls.db)
        cls.key = "S" * 44
        class Bound(Handler): pass
        Bound.ctx = ServiceContext(ROOT, cls.key, WorkspaceStore(cls.root / "operator.sqlite"),
                                   logical_db=cls.db)
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), Bound)
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join(timeout=5)
        cls.temp.cleanup()

    def setUp(self):
        self.db.unlink(missing_ok=True)
        fixture(self.db)

    def request(self, *, method="GET", token=None, origin=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.server.server_port, timeout=5)
        headers = {"Authorization": "Bearer " + (token if token is not None else self.key)}
        if origin is not None: headers["Origin"] = origin
        conn.request(method, "/api/v1/logical-fleet-observation", headers=headers)
        response = conn.getresponse()
        code = response.status
        result = json.loads(response.read())
        conn.close()
        return code, result

    def test_valid_http_read(self):
        status, v = self.request()
        self.assertEqual(status, 200)
        self.assertEqual(v["taskCounts"]["total"], 2)

    def test_auth_and_origin_enforced(self):
        self.assertEqual(self.request(token="unauthorized")[0], 401)
        self.assertEqual(self.request(origin="http://evil.example")[0], 403)
        self.assertEqual(self.request(origin="http://127.0.0.1:badport")[0], 403)

    def test_write_never_routes(self):
        self.assertEqual(self.request(method="PUT")[0], 404)

    def test_corrupt_source_is_503(self):
        with closing(sqlite3.connect(self.db)) as db:
            db.execute("DROP TABLE workers")
            db.commit()
        status, result = self.request()
        self.assertEqual(status, 503)
        self.assertFalse(result["dispatchAuthorized"])

    def test_unconfigured_source_is_503(self):
        from dataclasses import replace
        before = self.server.RequestHandlerClass.ctx
        try:
            self.server.RequestHandlerClass.ctx = replace(before, logical_db=None)
            self.assertEqual(self.request()[0], 503)
        finally:
            self.server.RequestHandlerClass.ctx = before


if __name__ == "__main__":
    unittest.main()
