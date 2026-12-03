"""Read-only KERNEL+ portfolio and Dataset Foundry v2.4 projections.

No worker dispatch, retired-site transitions, network access, imports, or
mutations to canonical state. The explicit local repository, ZIP and SQLite
paths are supplied by the owner; their contents are not treated as authority.
"""
from __future__ import annotations

import argparse
from contextlib import closing
import hashlib
import json
from pathlib import Path
import re
import sqlite3
from typing import Any
import zipfile

MAX_JSON_BYTES = 2_000_000
MAX_ARCHIVE_BYTES = 16_000_000
MAX_UNCOMPRESSED_BYTES = 32_000_000
HEX64 = re.compile(r"^[a-f0-9]{64}$")
INPUTS = {
    "surfaces": ("config/governance/control-surface-family-snapshot.v1.json", "kernel.control-surface-family-snapshot/v1"),
    "transfers": ("config/governance/consolidation-transfer-ledger.v1.json", "kernel.consolidation-transfer-ledger/v1"),
    "topology": ("config/governance/superapp-topology.v1.json", None),
}
FOUNDRY_MEMBER = "foundry_v24/RELEASE_v24.json"
METADATA_ONLY_TABLES = (
    "sources", "review_claims", "inventions", "invention_claims",
    "invention_edges", "experiments", "app_revisions",
    "v24_fetch_attempts", "v24_release_evidence",
)


class ProjectionError(ValueError):
    """A source cannot safely support the requested read-only projection."""


def _sha(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def _json(raw: bytes, label: str) -> dict:
    try:
        result = json.loads(raw.decode("utf-8"))
    except (ValueError, UnicodeDecodeError) as exc:
        raise ProjectionError(f"{label}: invalid UTF-8 JSON") from exc
    if not isinstance(result, dict):
        raise ProjectionError(f"{label}: expected object")
    return result


def _bounded_path(path: Path, limit: int) -> bytes:
    """No symlink or special file is eligible for source projection."""
    if path.is_symlink() or not path.is_file():
        raise ProjectionError("Source must be a regular, non-symlink file")
    if not 0 < path.stat().st_size <= limit:
        raise ProjectionError("Source outside bounded size")
    return path.read_bytes()


def _repo_file(root: Path, relative: str) -> bytes:
    # Only fixed, version-controlled relative paths are ever admitted.
    if relative not in {v[0] for v in INPUTS.values()}:
        raise ProjectionError("Source path not allowlisted")
    base = root.resolve(strict=True)
    if not base.is_dir():
        raise ProjectionError("Configured repository root missing")
    probe = base
    for part in Path(relative).parts:
        probe = probe / part
        if probe.is_symlink():
            raise ProjectionError("Repository source contains symlink")
    if not probe.resolve(strict=True).is_relative_to(base):
        raise ProjectionError("Repository source escaped root")
    return _bounded_path(probe, MAX_JSON_BYTES)


def _records(obj: dict, key: str, max_rows: int) -> list[dict]:
    result = obj.get(key)
    if not isinstance(result, list) or len(result) > max_rows or any(not isinstance(x, dict) for x in result):
        raise ProjectionError(f"{key}: invalid bounded record list")
    return result


def inspect_portfolio(root: Path) -> dict:
    """Derive overlap and transfer projections without editing canonical files."""
    inputs: dict[str, dict] = {}
    digests: dict[str, str] = {}
    for key, (relative, expected_schema) in INPUTS.items():
        raw = _repo_file(Path(root), relative)
        value = _json(raw, relative)
        if expected_schema and value.get("schema_version") != expected_schema:
            raise ProjectionError(f"{key}: unsupported source schema")
        inputs[key] = value
        digests[key] = _sha(raw)

    surfaces = _records(inputs["surfaces"], "surfaces", 1000)
    transfers = _records(inputs["transfers"], "transfers", 1000)
    indexed: dict[str, dict] = {}
    for item in surfaces:
        sid = item.get("surface_id")
        if not isinstance(sid, str) or not sid.startswith("CS-") or sid in indexed:
            raise ProjectionError("ControlSurface ID invalid or duplicated")
        for field in ("name", "family_id", "development_policy", "consolidation_state"):
            if not isinstance(item.get(field), str) or not item[field]:
                raise ProjectionError(f"Surface {sid} missing {field}")
        indexed[sid] = item

    by_source: dict[str, dict] = {}
    for row in transfers:
        src, target = row.get("source"), row.get("target")
        if not isinstance(src, str) or src in by_source or src not in indexed:
            raise ProjectionError("Transfer source unknown or duplicated")
        if target is not None and (not isinstance(target, str) or target not in indexed):
            raise ProjectionError("Transfer target absent from source registry")
        if row.get("physical_deletion_authorised") is True:
            raise ProjectionError("Physical deletion authority detected in input")
        by_source[src] = row

    groups: dict[str, list[str]] = {}
    entries = []
    for sid, row in sorted(indexed.items()):
        families = groups.setdefault(row["family_id"], [])
        families.append(sid)
        transfer = by_source.get(sid)
        entries.append({
            "id": sid, "name": row["name"], "family": row["family_id"],
            "provider": str(row.get("provider") or "unknown")[:100],
            "policy": row["development_policy"], "classification": row["consolidation_state"],
            "target": transfer.get("target") if transfer else row.get("canonical_replacement"),
            "transfer": transfer.get("kind") if transfer else None,
            "reportedGate": transfer.get("gate") if transfer else None,
            "disposition": transfer.get("disposition") if transfer else None,
            "evidenceRefs": len(row.get("evidence_refs") or []),
            "parityIndependentlyVerified": False,
            "retirementAuthorized": False,
        })
    family_rows = [
        {"id": family, "members": sorted(ids), "count": len(ids),
         "overlapCandidate": len(ids) > 1}
        for family, ids in sorted(groups.items())
    ]
    topology = inputs["topology"]
    if topology.get("projection_only") is not True:
        raise ProjectionError("Superapp topology must be projection-only")
    authorities = topology.get("platform_authorities")
    if not isinstance(authorities, dict) or not all(k in authorities for k in ("operator", "state", "execution")):
        raise ProjectionError("Missing platform authority boundaries")
    roles = {k: str(authorities[k].get("surface_id") or "") for k in ("operator", "state", "execution")}
    if any(not v or v not in indexed for v in roles.values()) or len(set(roles.values())) != 3:
        raise ProjectionError("Canonical platform roles must be separate and registered")
    return {
        "schema": "kernel.nexus.portfolio-projection/v1",
        "sourceDigests": digests,
        "snapshotCapturedAt": inputs["surfaces"].get("captured_at"),
        "sourceAuthority": "historical repository snapshots",
        "readOnly": True,
        "zeroSpend": True,
        "dispatchAuthorized": False,
        "retirementAuthorized": False,
        "sourceSignatureVerified": False,
        "roles": roles,
        "counts": {
            "registeredSurfaces": len(entries),
            "transfers": len(transfers),
            "families": len(family_rows),
            "overlapFamilies": sum(r["overlapCandidate"] for r in family_rows),
            "withoutTransfer": len(entries) - len(by_source),
        },
        "surfaces": entries,
        "families": family_rows,
        "warnings": [
            "Source file hashes prove local bytes only; not live OpsNode/worker authority.",
            "Historical READY migration gates do not prove current independent parity.",
            "No original Site or independent vertical data store is retired or modified.",
        ],
    }


def inspect_foundry_archive(archive: Path) -> dict:
    """Verify source ZIP bytes/CRC, then project its own release admission facts."""
    archive = Path(archive)
    raw = _bounded_path(archive, MAX_ARCHIVE_BYTES)
    digest = _sha(raw)
    try:
        with zipfile.ZipFile(archive) as z:
            infos = z.infolist()
            if not infos or len(infos) > 2000:
                raise ProjectionError("Foundry ZIP member count invalid")
            if sum(i.file_size for i in infos) > MAX_UNCOMPRESSED_BYTES:
                raise ProjectionError("Foundry ZIP inflated size limit exceeded")
            if len({i.filename for i in infos}) != len(infos):
                raise ProjectionError("Foundry ZIP has duplicated members")
            for item in infos:
                name = item.filename
                parts = name.replace("\\", "/").split("/")
                if (name.startswith(("/", "\\")) or ".." in parts or
                    "." in parts or ":" in name or len(name) > 250):
                    raise ProjectionError("Unsafe Foundry ZIP member")
                if ((item.external_attr >> 16) & 0o170000) == 0o120000:
                    raise ProjectionError("Foundry ZIP symlink forbidden")
            if FOUNDRY_MEMBER not in z.namelist():
                raise ProjectionError("Foundry v2.4 release manifest missing")
            if z.testzip() is not None:
                raise ProjectionError("Foundry ZIP CRC failure")
            info = z.getinfo(FOUNDRY_MEMBER)
            if info.file_size > 16_384:
                raise ProjectionError("Foundry release manifest too large")
            release = _json(z.read(FOUNDRY_MEMBER), FOUNDRY_MEMBER)
    except (zipfile.BadZipFile, OSError, RuntimeError) as exc:
        raise ProjectionError("Foundry archive malformed") from exc
    if release.get("release") != "2.4" or release.get("zero_spend") is not True:
        raise ProjectionError("Foundry release/version/ZERO_SPEND mismatch")
    for key in ("canonical_source_count_last_observed", "neural_vector_count_last_observed"):
        if type(release.get(key)) is not int or release[key] < 0 or release[key] > 1_000_000:
            raise ProjectionError("Foundry metadata count invalid")
    if release.get("unattended_crawler_certified") is not False or release.get("apk_build_new") is not False:
        raise ProjectionError("Release must explicitly hold crawler and APK gates")
    return {
        "schema": "kernel.nexus.foundry-projection/v1",
        "release": "2.4",
        "sourceSha256": digest,
        "archiveBytes": len(raw),
        "archiveEntries": len(infos),
        "researchRecordsLastObserved": release["canonical_source_count_last_observed"],
        "neuralVectorsLastObserved": release["neural_vector_count_last_observed"],
        "historicalObservationOnly": True,
        "contentRightsVerified": False,
        "crawlerCertified": False,
        "androidV24Built": False,
        "deviceV24Verified": False,
        "independentVerification": False,
        "readOnly": True,
        "dispatchAuthorized": False,
        "warnings": [
            "Last-observed source metadata is not current live dataset count.",
            "Source ZIP integrity does not certify crawler, licensing or Android APK.",
        ],
    }


def inspect_foundry_database(path: Path) -> dict:
    """Aggregate schema-v2.2+ SQLite counts without selecting content, notes or URLs."""
    path = Path(path)
    if path.is_symlink() or not path.is_file() or path.stat().st_size > 256_000_000:
        raise ProjectionError("Untrusted or oversized Foundry database")
    try:
        # No migrations, WAL checkpoint, writes, or table creation.
        with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True, timeout=1.5)) as db:
            db.execute("PRAGMA query_only=ON")
            tables = {x[0] for x in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            if "sources" not in tables:
                raise ProjectionError("Not a Foundry v2.2+ source registry")
            columns = {x[1] for x in db.execute("PRAGMA table_info(sources)")}
            if not {"id", "url", "title", "content_state", "license_state"}.issubset(columns):
                raise ProjectionError("Foundry sources schema mismatch")
            result = {t: int(db.execute("SELECT COUNT(*) FROM " + t).fetchone()[0])
                      for t in METADATA_ONLY_TABLES if t in tables}
            content = {str(a): int(b) for a, b in db.execute(
                "SELECT content_state,COUNT(*) FROM sources GROUP BY content_state"
            )}
            rights = {str(a): int(b) for a, b in db.execute(
                "SELECT license_state,COUNT(*) FROM sources GROUP BY license_state"
            )}
            integrity = db.execute("PRAGMA quick_check").fetchone()[0]
            if integrity != "ok":
                raise ProjectionError("Foundry SQLite quick_check failed")
    except sqlite3.Error as exc:
        raise ProjectionError("Foundry SQLite read-only inspection failed") from exc
    return {
        "schema": "kernel.nexus.foundry-db-projection/v1",
        "tables": result, "contentStates": content, "licenceStates": rights,
        "readOnly": True, "dataExported": False,
        "recordsIndependentlyVerified": False,
        "warning": "Local database counts are live-at-read only, not external source or licence verification.",
    }


def build_projection(repo: Path, archive: Path | None = None, database: Path | None = None) -> dict:
    portfolio = inspect_portfolio(repo)
    return {
        "schema": "kernel.nexus.unification-readonly/v1",
        "policy": "ZERO_SPEND", "readOnly": True,
        "dispatchAuthorized": False, "retirementAuthorized": False,
        "externalIndependentVerification": False,
        "portfolio": portfolio,
        "foundry": inspect_foundry_archive(archive) if archive is not None else None,
        "foundryDatabase": inspect_foundry_database(database) if database is not None else None,
        "missing": [
            "Original Sites export/parity and rollback before cutover",
            "Canonical execution Store/owner-lease API bridge, not another scheduler",
            "Shared MCP capability discovery with trusted principal and tool-call audit",
            "Foundry crawler transport/rights security certification",
            "Android v2.4 source build and physical acceptance",
            "Production identity, multi-user isolation and release QA",
        ],
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", type=Path, required=True)
    parser.add_argument("--foundry-archive", type=Path)
    parser.add_argument("--foundry-db", type=Path)
    args = parser.parse_args(argv)
    try:
        report = build_projection(args.repo, args.foundry_archive, args.foundry_db)
    except (ProjectionError, OSError) as exc:
        print(json.dumps({"error": str(exc), "readOnly": True, "dispatchAuthorized": False}))
        return 2
    print(json.dumps(report, ensure_ascii=False, sort_keys=True, separators=(",", ":")))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
