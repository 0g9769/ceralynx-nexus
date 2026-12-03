"""Exact-source, negative-security tests for canonical KERNEL runtime -> Nexus visibility."""
from __future__ import annotations
from contextlib import closing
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
from nexus_gateway import Handler, WorkspaceStore, ServiceContext, GateError
from nexus_runtime_projection import (
    RuntimeProjectionError, project_runtime, _digest
)


def fixture(path: Path) -> None:
    with closing(sqlite3.connect(path)) as db:
        db.executescript("""
        CREATE TABLE events (
            sequence INTEGER PRIMARY KEY AUTOINCREMENT, event_id TEXT, packet_id TEXT,
            event_type TEXT, actor TEXT, timestamp TEXT, previous_hash TEXT,
            event_hash TEXT, payload TEXT
        );
        CREATE TABLE queue (
            job_id TEXT,packet_id TEXT,capability TEXT,status TEXT,
            attempts INTEGER,max_attempts INTEGER,updated_at TEXT,payload TEXT
        );
        CREATE TABLE workers (
            worker_id TEXT,status TEXT,capabilities TEXT,last_seen TEXT,metadata TEXT
        );
        """)
        db.execute("INSERT INTO queue VALUES(?,?,?,?,?,?,?,?)",
                   ("JOB-01", "PKT-01", "autoceralynx.verify.chain", "DONE",
                    1, 2, "2026-11-22T00:00:00Z", '{"secret":"NOT_FOR_UI"}'))
        db.execute("INSERT INTO workers VALUES(?,?,?,?,?)",
                   ("worker-local", "ONLINE", '["autoceralynx.verify.chain"]',
                    "2026-11-22T00:00:00Z", '{"token":"NOT_FOR_UI"}'))
        prior = "0" * 64
        for n in range(2):
            body = {
                "event_id": "EV-%s" % n, "packet_id": "PKT-01",
                "event_type": "JOB_COMPLETED" if n else "JOB_ENQUEUED",
                "actor": "local-worker", "timestamp": "2026-11-22T00:00:00Z",
                "previous_hash": prior, "payload": {"job_id": "JOB-01", "n": n},
            }
            hashed = _digest(body)
            db.execute("INSERT INTO events(event_id,packet_id,event_type,actor,timestamp,previous_hash,event_hash,payload) VALUES(?,?,?,?,?,?,?,?)",
                       (body["event_id"], body["packet_id"], body["event_type"],
                        body["actor"], body["timestamp"], prior, hashed,
                        json.dumps(body["payload"])))
            prior = hashed
        db.commit()


class RuntimeProjectionTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db = Path(self.temp.name) / "canonical.sqlite"
        fixture(self.db)

    def tearDown(self):
        self.temp.cleanup()

    def sql(self, sql, args=()):
        with closing(sqlite3.connect(self.db)) as db:
            db.execute(sql, args)
            db.commit()

    def test_integrity_and_explicit_non_authority(self):
        before = hashlib.sha256(self.db.read_bytes()).hexdigest()
        value = project_runtime(self.db, "pixel9a")
        self.assertEqual(value["schema"], "kernel.nexus.runtime-observation/v1")
        self.assertEqual(value["sourceIntegrity"]["eventsVerified"], 2)
        self.assertEqual(value["sourceIntegrity"]["integrity"], "PASS")
        self.assertEqual(value["jobCounts"]["total"], 1)
        self.assertEqual(value["workerCounts"]["registered"], 1)
        self.assertFalse(value["independentlyVerified"])
        self.assertFalse(value["dispatchAuthorized"])
        self.assertFalse(value["nexusRegistryLinked"])
        self.assertFalse(value["workers"][0]["currentlyReachableVerified"])
        self.assertFalse(value["jobs"][0]["resultArtifactVerified"])
        self.assertEqual(before, hashlib.sha256(self.db.read_bytes()).hexdigest())
        self.assertNotIn("NOT_FOR_UI", json.dumps(value))
        self.assertNotIn(str(self.db), json.dumps(value))

    def test_modified_event_digest_fails_closed(self):
        self.sql("UPDATE events SET payload='{}' WHERE event_id='EV-1'")
        with self.assertRaisesRegex(RuntimeProjectionError, "digest mismatch"):
            project_runtime(self.db)

    def test_missing_predecessor_fails_closed(self):
        self.sql("UPDATE events SET previous_hash=? WHERE event_id='EV-1'", ("f" * 64,))
        with self.assertRaisesRegex(RuntimeProjectionError, "predecessor"):
            project_runtime(self.db)

    def test_deleted_event_chain_fails_closed(self):
        self.sql("DELETE FROM events")
        with self.assertRaisesRegex(RuntimeProjectionError, "no auditable"):
            project_runtime(self.db)

    def test_missing_queue_schema_rejected(self):
        self.sql("DROP TABLE queue")
        with self.assertRaisesRegex(RuntimeProjectionError, "tables missing"):
            project_runtime(self.db)

    def test_malformed_worker_capabilities_rejected(self):
        self.sql("UPDATE workers SET capabilities='{}'")
        with self.assertRaisesRegex(RuntimeProjectionError, "out of bounds"):
            project_runtime(self.db)

    def test_symlink_rejected(self):
        link = Path(self.temp.name) / "link.sqlite"
        link.symlink_to(self.db)
        with self.assertRaisesRegex(RuntimeProjectionError, "regular file"):
            project_runtime(link)

    def test_missing_source_rejected(self):
        with self.assertRaises(RuntimeProjectionError):
            project_runtime(Path(self.temp.name) / "none")

    def test_no_control_characters_in_alias(self):
        with self.assertRaises(RuntimeProjectionError):
            project_runtime(self.db, "foo\nbar")


class RuntimeGatewayTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        root = Path(cls.temp.name)
        cls.runtime = root / "runtime.sqlite"
        fixture(cls.runtime)
        cls.store = WorkspaceStore(root / "nexus.sqlite")
        cls.token = "V" * 48
        class Bound(Handler):
            pass
        Bound.ctx = ServiceContext(ROOT, cls.token, cls.store,
                                   runtime_db=cls.runtime, runtime_alias="test-worker")
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), Bound)
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    def setUp(self):
        # HTTP endpoint tests share one service but never share mutable source state.
        self.runtime.unlink(missing_ok=True)
        fixture(self.runtime)

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join(timeout=5)
        cls.temp.cleanup()

    def request(self, path="/api/v1/runtime-observation", *, method="GET", token=None, origin=None, body=None, headers=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.server.server_port, timeout=5)
        opts = {"Authorization": "Bearer " + (token if token is not None else self.token)}
        if origin is not None:
            opts["Origin"] = origin
        if headers:
            opts.update(headers)
        conn.request(method, path, body=body, headers=opts)
        result = conn.getresponse()
        status = result.status
        payload = json.loads(result.read())
        conn.close()
        return status, payload

    def test_only_authorized_read_succeeds(self):
        status, data = self.request()
        self.assertEqual(status, 200)
        self.assertEqual(data["sourceAlias"], "test-worker")
        self.assertEqual(data["sourceIntegrity"]["eventsVerified"], 2)

    def test_authentication_and_origin_enforced(self):
        self.assertEqual(self.request(token="wrong")[0], 401)
        self.assertEqual(self.request(origin="https://other.example")[0], 403)
        self.assertEqual(self.request(origin="http://localhost:invalid")[0], 403)

    def test_writes_not_allowed(self):
        self.assertEqual(self.request(method="PUT", body="{}")[0], 404)

    def test_corrupted_source_returns_503_not_false_green(self):
        with closing(sqlite3.connect(self.runtime)) as db:
            db.execute("UPDATE events SET event_hash='bad' WHERE event_id='EV-1'")
            db.commit()
        status, result = self.request()
        self.assertEqual(status, 503)
        self.assertFalse(result["dispatchAuthorized"])

    def test_missing_runtime_configuration_is_503(self):
        previous = self.server.RequestHandlerClass.ctx
        try:
            from dataclasses import replace
            self.server.RequestHandlerClass.ctx = replace(previous, runtime_db=None)
            self.assertEqual(self.request()[0], 503)
        finally:
            self.server.RequestHandlerClass.ctx = previous


if __name__ == "__main__":
    unittest.main()
