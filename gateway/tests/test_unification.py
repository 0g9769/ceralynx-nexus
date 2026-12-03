"""Offline regression for source-owned Nexus/Foundry read-only convergence."""
from __future__ import annotations

import copy
import hashlib
import json
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest
import zipfile

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE))
from nexus_unification import (
    ProjectionError, inspect_portfolio, inspect_foundry_archive,
    inspect_foundry_database, build_projection, main,
)


def fixture(root: Path) -> None:
    config = root / "config/governance"
    config.mkdir(parents=True, exist_ok=True)
    surf = [
        {"surface_id": "CS-REPO-KERNEL-OPERATOR", "name": "Operator", "family_id": "OPS", "provider": "GitHub", "development_policy": "CANONICAL_ONLY", "consolidation_state": "CANONICAL", "evidence_refs": ["local-check"]},
        {"surface_id": "CS-BASE44-OPSNODE", "name": "OpsNode", "family_id": "STATE", "provider": "Base44", "development_policy": "CANONICAL_ONLY", "consolidation_state": "CANONICAL", "evidence_refs": []},
        {"surface_id": "CS-BASE44-KERNEL-FABRIC", "name": "KERNEL Fabric", "family_id": "WORKERS", "provider": "Base44", "development_policy": "CANONICAL_ONLY", "consolidation_state": "CANONICAL", "evidence_refs": []},
        {"surface_id": "CS-FLOOT-KERNEL-OPERATOR", "name": "Old Shell", "family_id": "OPS", "provider": "Floot", "development_policy": "HOLD", "consolidation_state": "RETIRE_AFTER_MIGRATION", "canonical_replacement": "CS-REPO-KERNEL-OPERATOR", "evidence_refs": []},
    ]
    migration = [{"source": "CS-FLOOT-KERNEL-OPERATOR", "target": "CS-REPO-KERNEL-OPERATOR", "kind": "PLATFORM_SHELL_CUTOVER", "gate": "READY", "disposition": "FROZEN", "physical_deletion_authorised": False}]
    top = {"projection_only": True, "platform_authorities": {
        "operator": {"surface_id": "CS-REPO-KERNEL-OPERATOR"},
        "state": {"surface_id": "CS-BASE44-OPSNODE"},
        "execution": {"surface_id": "CS-BASE44-KERNEL-FABRIC"},
    }}
    for name, value in (
        ("control-surface-family-snapshot.v1.json", {"schema_version": "kernel.control-surface-family-snapshot/v1", "captured_at": "2026-10-25T07:50:00Z", "surfaces": surf}),
        ("consolidation-transfer-ledger.v1.json", {"schema_version": "kernel.consolidation-transfer-ledger/v1", "transfers": migration}),
        ("superapp-topology.v1.json", top),
    ):
        (config / name).write_text(json.dumps(value), encoding="utf-8")


def archive(path: Path, *, release="2.4", member="foundry_v24/RELEASE_v24.json", corrupt=False) -> None:
    data = {
        "release": release, "zero_spend": True,
        "canonical_source_count_last_observed": 122,
        "neural_vector_count_last_observed": 122,
        "unattended_crawler_certified": False, "apk_build_new": False,
    }
    with zipfile.ZipFile(path, "w") as z:
        z.writestr(member, json.dumps(data))
        z.writestr("foundry_v24/README_v24.md", "Offline release; no live crawler.")


def database(path: Path) -> None:
    with sqlite3.connect(path) as db:
        db.executescript("""
            CREATE TABLE sources(id TEXT,url TEXT,title TEXT,content_state TEXT,license_state TEXT);
            INSERT INTO sources VALUES('a','https://example.org/a','Sample','RECEIPT_ONLY','UNVERIFIED');
            INSERT INTO sources VALUES('b','https://example.org/b','Sample','FULLTEXT_VERIFIED','VERIFIED_REUSE');
            CREATE TABLE review_claims(id TEXT);
            CREATE TABLE inventions(id TEXT);
            INSERT INTO inventions VALUES('invented');
            CREATE TABLE experiments(id TEXT);
            INSERT INTO experiments VALUES('measured');
            CREATE TABLE v24_fetch_attempts(id TEXT);
        """)


class Portfolio(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        fixture(self.root)

    def tearDown(self):
        self.tmp.cleanup()

    def test_partition_and_canonical_roles(self):
        report = inspect_portfolio(self.root)
        self.assertEqual(report["counts"]["registeredSurfaces"], 4)
        self.assertEqual(report["counts"]["transfers"], 1)
        self.assertEqual(report["counts"]["overlapFamilies"], 1)
        self.assertEqual(len(set(report["roles"].values())), 3)

    def test_no_retirement_or_dispatch_authority(self):
        r = inspect_portfolio(self.root)
        self.assertFalse(r["dispatchAuthorized"])
        self.assertFalse(r["retirementAuthorized"])
        self.assertTrue(all(not x["retirementAuthorized"] for x in r["surfaces"]))
        self.assertTrue(all(not x["parityIndependentlyVerified"] for x in r["surfaces"]))

    def test_source_digest_matches_actual_file(self):
        path = self.root / "config/governance/control-surface-family-snapshot.v1.json"
        self.assertEqual(inspect_portfolio(self.root)["sourceDigests"]["surfaces"], hashlib.sha256(path.read_bytes()).hexdigest())

    def test_reject_duplicate_surface(self):
        path = self.root / "config/governance/control-surface-family-snapshot.v1.json"
        value = json.loads(path.read_text())
        value["surfaces"].append(copy.deepcopy(value["surfaces"][0]))
        path.write_text(json.dumps(value))
        with self.assertRaisesRegex(ProjectionError, "duplicated"):
            inspect_portfolio(self.root)

    def test_reject_unknown_transfer_target(self):
        path = self.root / "config/governance/consolidation-transfer-ledger.v1.json"
        value = json.loads(path.read_text())
        value["transfers"][0]["target"] = "CS-UNKNOWN"
        path.write_text(json.dumps(value))
        with self.assertRaisesRegex(ProjectionError, "absent"):
            inspect_portfolio(self.root)

    def test_reject_destructive_authority_input(self):
        path = self.root / "config/governance/consolidation-transfer-ledger.v1.json"
        value = json.loads(path.read_text())
        value["transfers"][0]["physical_deletion_authorised"] = True
        path.write_text(json.dumps(value))
        with self.assertRaisesRegex(ProjectionError, "deletion"):
            inspect_portfolio(self.root)

    def test_reject_missing_role(self):
        path = self.root / "config/governance/superapp-topology.v1.json"
        value = json.loads(path.read_text())
        value["platform_authorities"]["state"]["surface_id"] = "CS-REPO-KERNEL-OPERATOR"
        path.write_text(json.dumps(value))
        with self.assertRaisesRegex(ProjectionError, "separate"):
            inspect_portfolio(self.root)

    def test_reject_symlink_to_external_content(self):
        path = self.root / "config/governance/superapp-topology.v1.json"
        outside = self.root / "elsewhere.json"
        outside.write_bytes(path.read_bytes())
        path.unlink()
        try:
            path.symlink_to(outside)
        except (OSError, NotImplementedError):
            self.skipTest("symlink creation not supported on this OS")
        with self.assertRaisesRegex(ProjectionError, "symlink"):
            inspect_portfolio(self.root)

    def test_reject_invalid_schema(self):
        path = self.root / "config/governance/control-surface-family-snapshot.v1.json"
        value = json.loads(path.read_text())
        value["schema_version"] = "unsupported"
        path.write_text(json.dumps(value))
        with self.assertRaisesRegex(ProjectionError, "schema"):
            inspect_portfolio(self.root)

    def test_no_source_mutation(self):
        files = list((self.root / "config/governance").iterdir())
        before = {str(x): hashlib.sha256(x.read_bytes()).hexdigest() for x in files}
        inspect_portfolio(self.root)
        after = {str(x): hashlib.sha256(x.read_bytes()).hexdigest() for x in files}
        self.assertEqual(before, after)


class Foundry(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        fixture(self.root)
        self.zip = self.root / "foundry_v24.zip"
        archive(self.zip)

    def tearDown(self):
        self.tmp.cleanup()

    def test_real_release_projection_metadata_only(self):
        result = inspect_foundry_archive(self.zip)
        self.assertEqual(result["researchRecordsLastObserved"], 122)
        self.assertFalse(result["crawlerCertified"])
        self.assertFalse(result["androidV24Built"])
        self.assertFalse(result["independentVerification"])
        self.assertEqual(result["sourceSha256"], hashlib.sha256(self.zip.read_bytes()).hexdigest())

    def test_missing_manifest_rejected(self):
        archive(self.zip, member="README.json")
        with self.assertRaisesRegex(ProjectionError, "manifest missing"):
            inspect_foundry_archive(self.zip)

    def test_wrong_release_rejected(self):
        archive(self.zip, release="2.5")
        with self.assertRaisesRegex(ProjectionError, "mismatch"):
            inspect_foundry_archive(self.zip)

    def test_zip_traversal_rejected(self):
        with zipfile.ZipFile(self.zip, "a") as z:
            z.writestr("../escape", "ignored")
        with self.assertRaisesRegex(ProjectionError, "Unsafe"):
            inspect_foundry_archive(self.zip)

    def test_corrupt_zip_rejected(self):
        self.zip.write_bytes(b"not a zip")
        with self.assertRaisesRegex(ProjectionError, "malformed"):
            inspect_foundry_archive(self.zip)

    def test_db_aggregate_does_not_leak_raw_content(self):
        path = self.root / "foundry.db"
        database(path)
        summary = inspect_foundry_database(path)
        self.assertEqual(summary["tables"]["sources"], 2)
        self.assertEqual(summary["tables"]["inventions"], 1)
        self.assertEqual(summary["contentStates"]["RECEIPT_ONLY"], 1)
        self.assertFalse(summary["dataExported"])
        self.assertNotIn("example.org", json.dumps(summary))

    def test_db_read_only_no_table_migration(self):
        path = self.root / "foundry.db"
        database(path)
        before = path.read_bytes()
        inspect_foundry_database(path)
        self.assertEqual(before, path.read_bytes())

    def test_db_mismatch_rejected(self):
        path = self.root / "not-foundry.db"
        sqlite3.connect(path).close()
        with self.assertRaisesRegex(ProjectionError, "source registry"):
            inspect_foundry_database(path)

    def test_build_projection_keeps_independence_boundaries(self):
        db = self.root / "foundry.db"
        database(db)
        result = build_projection(self.root, self.zip, db)
        self.assertFalse(result["dispatchAuthorized"])
        self.assertFalse(result["retirementAuthorized"])
        self.assertEqual(result["foundry"]["release"], "2.4")
        self.assertEqual(result["foundryDatabase"]["tables"]["sources"], 2)

    def test_cli_rejects_bad_archive(self):
        self.zip.write_text("not a zip")
        self.assertEqual(main(["--repo", str(self.root), "--foundry-archive", str(self.zip)]), 2)


if __name__ == "__main__":
    unittest.main()
