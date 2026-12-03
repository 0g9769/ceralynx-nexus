"""HTTP acceptance for the Nexus read-only convergence endpoint."""
from __future__ import annotations

import http.client
import json
from pathlib import Path
import sys
import tempfile
import threading
import unittest
import zipfile
from http.server import ThreadingHTTPServer

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from nexus_gateway import Handler, WorkspaceStore, ServiceContext
from test_unification import fixture, archive, database


class ConvergenceHTTP(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        base = Path(cls.temp.name)
        cls.repo = base / "local-source"
        cls.repo.mkdir()
        fixture(cls.repo)
        cls.foundry = base / "v24.zip"
        archive(cls.foundry)
        cls.db = base / "foundry.db"
        database(cls.db)
        cls.token = "R" * 48
        ctx = ServiceContext(ROOT, cls.token, WorkspaceStore(base / "nexus.sqlite"), cls.repo, "Local", cls.foundry, cls.db)
        class Bound(Handler):
            pass
        Bound.ctx = ctx
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), Bound)
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join(timeout=5)
        cls.temp.cleanup()

    def request(self, path="/api/v1/unification", method="GET", headers=None, body=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.server.server_port, timeout=5)
        request_headers = {"Authorization": "Bearer " + self.token, "Accept": "application/json"}
        request_headers.update(headers or {})
        conn.request(method, path, body=body, headers=request_headers)
        response = conn.getresponse()
        code = response.status
        data = response.read()
        conn.close()
        return code, json.loads(data)

    def test_authenticated_projection_contains_canonical_and_foundry(self):
        status, data = self.request()
        self.assertEqual(status, 200)
        self.assertEqual(data["schema"], "kernel.nexus.unification-readonly/v1")
        self.assertEqual(data["portfolio"]["counts"]["registeredSurfaces"], 4)
        self.assertEqual(data["foundry"]["researchRecordsLastObserved"], 122)
        self.assertEqual(data["foundryDatabase"]["tables"]["sources"], 2)
        self.assertFalse(data["dispatchAuthorized"])
        self.assertFalse(data["retirementAuthorized"])

    def test_bearer_is_mandatory(self):
        status, data = self.request(headers={"Authorization": "Bearer bad"})
        self.assertEqual(status, 401)
        self.assertEqual(data["error"], "Authentication required")

    def test_browser_wrong_origin_fails(self):
        status, data = self.request(headers={"Origin": "https://example.com"})
        self.assertEqual(status, 403)
        self.assertIn("Origin", data["error"])

    def test_unknown_api_cannot_mutate_fleet(self):
        status, data = self.request(method="PUT", body=b"{}", headers={"Content-Length": "2"})
        self.assertEqual(status, 404)
        self.assertEqual(data["error"], "Unknown endpoint")

    def test_repeated_read_does_not_append_gateway_audit_events(self):
        _, before = self.request("/api/v1/events")
        _, one = self.request()
        _, two = self.request()
        _, after = self.request("/api/v1/events")
        self.assertEqual(one, two)
        self.assertEqual(before["events"], after["events"])

    def test_local_file_corruption_fails_closed(self):
        path = self.repo / "config/governance/superapp-topology.v1.json"
        original = path.read_bytes()
        try:
            path.write_text("{}")
            status, result = self.request()
            self.assertEqual(status, 503)
            self.assertFalse(result["dispatchAuthorized"])
            self.assertNotIn(str(self.repo), json.dumps(result))
        finally:
            path.write_bytes(original)


if __name__ == "__main__":
    unittest.main()
