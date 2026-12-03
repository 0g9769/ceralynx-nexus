import copy
import json
from pathlib import Path
import sqlite3
import tempfile
import threading
import unittest
from unittest.mock import patch
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import dispatcher as d

class FieldOSDispatcherAcceptance(unittest.TestCase):
    # Keep legacy concurrency/recovery acceptance isolated from newly seeded
    # independent lanes, while testing the full queue separately below.
    def setUp(self):
        previous = tuple(x for x in d.QUEUE if x[0] not in {
            "ac-canonical-registry-20261118", "ac-intent-registry-v2",
            "ac-negative-registry-v2", "joint-fieldos-auto-registry-v2"})
        scoped = patch.object(d,"QUEUE",previous)
        scoped.start()
        self.addCleanup(scoped.stop)

    def test_three_domain_workflow_packs(self):
        packs = d.packs()
        self.assertEqual({p["domain"] for p in packs},
                         {"maintenance", "project_management", "research"})
        for p in packs:
            self.assertTrue(d.validate_pack(p))
            self.assertEqual(p["steps"][-1]["kind"], "report")
            self.assertEqual(d.workflow_document(p)["schema"], "kernel.fieldos.workflow/v1")

    def test_fail_closed_unknown_action(self):
        for kind in ("shell", "root", "network", "exec", "payment"):
            p = copy.deepcopy(d.packs()[0])
            p["steps"][0]["kind"] = kind
            with self.assertRaises(ValueError):
                d.validate_pack(p)

    def test_duplicate_step_and_field_rejected(self):
        p = copy.deepcopy(d.packs()[0])
        p["steps"][1]["id"] = p["steps"][0]["id"]
        with self.assertRaises(ValueError):
            d.validate_pack(p)
        p = copy.deepcopy(d.packs()[0])
        p["steps"][0]["fields"].append(p["steps"][0]["fields"][0])
        with self.assertRaises(ValueError):
            d.validate_pack(p)

    def test_missing_terminator_and_bad_version_rejected(self):
        p = copy.deepcopy(d.packs()[0])
        p["steps"].pop()
        with self.assertRaises(ValueError):
            d.validate_pack(p)
        p = copy.deepcopy(d.packs()[0])
        p["version"] = True
        with self.assertRaises(ValueError):
            d.validate_pack(p)

    def test_dependencies_and_expired_lease_recovery(self):
        with tempfile.TemporaryDirectory() as tmp:
            c = d.connect(Path(tmp)/"test.sqlite3")
            self.addCleanup(c.close)
            d.seed(c)
            first = d.claim(c, "owner1", now=1000)
            self.assertEqual(first["job_id"], "g3-workflow-packs")
            second = d.claim(c, "owner2", now=1001)
            self.assertEqual(second["job_id"], "ac-intent-contract")
            self.assertIsNone(d.claim(c, "owner3", now=1002))
            recovered = d.claim(c, "owner3", now=1301)
            self.assertEqual(recovered["job_id"], first["job_id"])
            self.assertEqual(c.execute("SELECT attempts FROM commercial_jobs WHERE job_id=?", (first["job_id"],)).fetchone()[0], 2)
            c.close()

    def test_independent_jobs_not_accepted_before_dependency(self):
        with tempfile.TemporaryDirectory() as tmp:
            c = d.connect(Path(tmp)/"test.sqlite3")
            self.addCleanup(c.close)
            d.seed(c)
            j = d.claim(c, "owner1", now=1000)
            self.assertEqual(j["job_id"], "g3-workflow-packs")
            other_lane = d.claim(c, "owner2", now=1001)
            self.assertEqual(other_lane["job_id"], "ac-intent-contract")
            self.assertIsNone(d.claim(c, "owner3", now=1002))
            self.assertEqual(c.execute("SELECT COUNT(*) FROM commercial_jobs WHERE status='ACCEPTED'").fetchone()[0], 0)
            c.close()

    def test_concurrent_claim_exclusive(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp)/"test.sqlite3"
            c = d.connect(db)
            d.seed(c)
            c.close()
            barrier = threading.Barrier(2)
            output = []
            def worker(owner):
                local = d.connect(db)
                try:
                    barrier.wait(timeout=5)
                    item = d.claim(local, owner, now=1000)
                    output.append(item["job_id"] if item else None)
                finally:
                    local.close()
            a = threading.Thread(target=worker, args=("a",))
            b = threading.Thread(target=worker, args=("b",))
            a.start(); b.start(); a.join(timeout=8); b.join(timeout=8)
            self.assertEqual(sorted(str(x) for x in output), ["ac-intent-contract", "g3-workflow-packs"])

    def test_idempotent_seed(self):
        with tempfile.TemporaryDirectory() as tmp:
            c = d.connect(Path(tmp)/"test.sqlite3")
            self.addCleanup(c.close)
            d.seed(c)
            d.seed(c)
            self.assertEqual(c.execute("SELECT COUNT(*) FROM commercial_jobs").fetchone()[0], len(d.QUEUE))
            c.close()

    def test_receipt_contracts_and_no_unsafe_effects(self):
        root = Path(__file__).resolve().parent
        for name in ("g3-workflow-packs", "g11-domain-fixtures",
                     "g4-execution-contract", "g6-connector-contract"):
            r = json.loads((root/"receipts"/(name+".json")).read_text())
            self.assertEqual(r["status"], "ACCEPTED")
            self.assertIn("not verified", r["acceptance_scope"])
        connectors = json.loads((root/"candidates"/"connector-contract.v1.json").read_text())
        self.assertEqual(connectors["default_permissions"], [])
        self.assertEqual(connectors["sensitive_operations"], "human_approval_required")
        fixtures = json.loads((root/"candidates"/"domain-fixture-proofs.v1.json").read_text())
        self.assertTrue(fixtures["provisional_only"])
        self.assertTrue(all(x["side_effects"] == 0 for x in fixtures["results"]))

if __name__ == "__main__":
    unittest.main(verbosity=2)
