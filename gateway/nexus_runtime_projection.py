"""Read-only projection of an explicitly configured KERNEL canonical SQLite runtime.

This module is NOT a runner, scheduler, device attestation, or Nexus MCP job intake.
It validates the runtime event hash chain independently of the runtime service,
then publishes bounded, non-secret job/worker observations for the Nexus UI.
"""
from __future__ import annotations

from contextlib import closing
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sqlite3

MAX_EVENTS = 200_000
MAX_JOBS = 100
MAX_WORKERS = 100
MAX_DB_BYTES = 2_000_000_000
REQUIRED = {
    "events": {"sequence", "event_id", "packet_id", "event_type", "actor",
               "timestamp", "previous_hash", "event_hash", "payload"},
    "queue": {"job_id", "packet_id", "capability", "status", "attempts",
              "max_attempts", "updated_at"},
    "workers": {"worker_id", "status", "capabilities", "last_seen"},
}


class RuntimeProjectionError(ValueError):
    """Live source is unavailable, malformed or fails a required evidence gate."""


def _digest(value: object) -> str:
    return hashlib.sha256(json.dumps(
        value, sort_keys=True, separators=(",", ":"), ensure_ascii=False
    ).encode("utf-8")).hexdigest()


def _nonsecret(text: object, bound: int = 160) -> str:
    if not isinstance(text, str) or not 0 < len(text) <= bound:
        raise RuntimeProjectionError("Malformed bounded runtime identifier")
    if any(ord(c) < 32 for c in text):
        raise RuntimeProjectionError("Runtime field contains control characters")
    return text


def heartbeat_age(raw: object, now: datetime) -> int | None:
    if not isinstance(raw, str):
        return None
    try:
        stamp = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        if stamp.tzinfo is None:
            return None
        return int((now - stamp.astimezone(timezone.utc)).total_seconds())
    except (TypeError, ValueError, OverflowError):
        return None


def _bounded_count(db: sqlite3.Connection, table: str, maximum: int) -> int:
    number = db.execute("SELECT COUNT(*) FROM " + table).fetchone()[0]
    if type(number) is not int or number > maximum:
        raise RuntimeProjectionError("Canonical runtime projection exceeds safety bound")
    return number


def _check_source(db: sqlite3.Connection) -> None:
    tables = {row[0] for row in db.execute(
        "SELECT name FROM sqlite_master WHERE type='table'"
    )}
    if not set(REQUIRED).issubset(tables):
        raise RuntimeProjectionError("Canonical runtime registry tables missing")
    for table, required in REQUIRED.items():
        present = {row[1] for row in db.execute("PRAGMA table_info(" + table + ")")}
        if not required.issubset(present):
            raise RuntimeProjectionError("Canonical runtime registry schema mismatch")
    if db.execute("PRAGMA quick_check").fetchone()[0] != "ok":
        raise RuntimeProjectionError("Canonical runtime SQLite quick check failed")


def _verify_events(db: sqlite3.Connection) -> dict:
    event_count = _bounded_count(db, "events", MAX_EVENTS)
    prior = "0" * 64
    seen = 0
    for row in db.execute(
        "SELECT event_id,packet_id,event_type,actor,timestamp,previous_hash,"
        "event_hash,payload FROM events ORDER BY sequence"
    ):
        seen += 1
        if row["previous_hash"] != prior:
            raise RuntimeProjectionError("Canonical runtime event predecessor mismatch")
        try:
            payload = json.loads(row["payload"])
            body = {
                "event_id": row["event_id"], "packet_id": row["packet_id"],
                "event_type": row["event_type"], "actor": row["actor"],
                "timestamp": row["timestamp"], "previous_hash": row["previous_hash"],
                "payload": payload,
            }
            calculated = _digest(body)
        except (TypeError, ValueError, UnicodeError) as exc:
            raise RuntimeProjectionError("Canonical runtime event malformed") from exc
        if calculated != row["event_hash"]:
            raise RuntimeProjectionError("Canonical runtime event digest mismatch")
        prior = row["event_hash"]
    if seen != event_count:
        raise RuntimeProjectionError("Canonical runtime event count changed during read")
    return {"integrity": "PASS", "eventsVerified": seen, "head": prior,
            "scope": "LOCAL_HASH_CHAIN_ONLY", "deviceAttested": False}


def _jobs(db: sqlite3.Connection) -> tuple[dict, list]:
    groups = {}
    for status, count in db.execute("SELECT status,COUNT(*) FROM queue GROUP BY status"):
        groups[_nonsecret(status, 60)] = count
    total = sum(groups.values())
    rows = []
    for row in db.execute(
        "SELECT job_id,packet_id,capability,status,attempts,max_attempts,updated_at "
        "FROM queue ORDER BY updated_at DESC,job_id DESC LIMIT ?", (MAX_JOBS,)
    ):
        rows.append({
            "jobId": _nonsecret(row["job_id"]), "packetId": _nonsecret(row["packet_id"]),
            "capability": _nonsecret(row["capability"]),
            "reportedStatus": _nonsecret(row["status"], 60),
            "attempts": row["attempts"], "maxAttempts": row["max_attempts"],
            "updatedAt": _nonsecret(row["updated_at"], 80),
            "resultArtifactVerified": False, "deviceExecutionAttested": False,
        })
    return {"total": total, "byReportedStatus": groups, "shown": len(rows)}, rows


def _workers(db: sqlite3.Connection) -> tuple[dict, list]:
    count = _bounded_count(db, "workers", MAX_WORKERS)
    rows = []
    for row in db.execute(
        "SELECT worker_id,status,capabilities,last_seen FROM workers ORDER BY worker_id LIMIT ?",
        (MAX_WORKERS,)
    ):
        try:
            capabilities = json.loads(row["capabilities"])
        except (TypeError, ValueError) as exc:
            raise RuntimeProjectionError("Worker capability registry invalid") from exc
        if not isinstance(capabilities, list) or len(capabilities) > 100:
            raise RuntimeProjectionError("Worker capability registry out of bounds")
        seen = _nonsecret(row["last_seen"], 80)
        age = heartbeat_age(seen, datetime.now(timezone.utc))
        rows.append({
            "workerId": _nonsecret(row["worker_id"]),
            "reportedStatus": _nonsecret(row["status"], 60),
            "lastSeen": seen,
            "heartbeatAgeSeconds": age,
            "heartbeatRecent": bool(age is not None and -30 <= age <= 180),
            "capabilities": [_nonsecret(x, 120) for x in capabilities],
            "deviceIdentityAttested": False,
            "currentlyReachableVerified": False,
        })
    return {"registered": count, "reportedOnline": sum(
        x["reportedStatus"] == "ONLINE" for x in rows
    ), "recentHeartbeats": sum(x["heartbeatRecent"] for x in rows),
        "staleOrInvalidHeartbeats": sum(not x["heartbeatRecent"] for x in rows),
        "liveIdentityVerified": 0}, rows


def project_runtime(db_path: Path, source_alias: str = "owner-runtime") -> dict:
    """Snapshot read-only database state, never writes, recovers leases or dispatches."""
    alias = _nonsecret(source_alias, 80)
    path = Path(db_path).expanduser()
    try:
        if path.is_symlink() or not path.is_file():
            raise RuntimeProjectionError("Runtime source must be an existing regular file")
        size = path.stat().st_size
        if not 0 < size <= MAX_DB_BYTES:
            raise RuntimeProjectionError("Runtime database size outside allowed bounds")
        uri = path.resolve().as_uri() + "?mode=ro"
        with closing(sqlite3.connect(uri, uri=True, timeout=2.0)) as db:
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA query_only=ON")
            db.execute("BEGIN")
            _check_source(db)
            chain = _verify_events(db)
            jobs_summary, jobs = _jobs(db)
            workers_summary, workers = _workers(db)
            if jobs_summary["total"] and not chain["eventsVerified"]:
                raise RuntimeProjectionError("Runtime queue has no auditable event history")
    except sqlite3.Error as exc:
        raise RuntimeProjectionError("Read-only canonical runtime query failed") from exc
    return {
        "schema": "kernel.nexus.runtime-observation/v1",
        "policy": "ZERO_SPEND",
        "collectedAt": datetime.now(timezone.utc).isoformat(),
        "sourceAlias": alias,
        "sourceAuthority": "explicit-owner-local-runtime-sqlite",
        "readOnly": True,
        "dispatchAuthorized": False,
        "nexusRegistryLinked": False,
        "independentlyVerified": False,
        "workerDeviceIdentityAttested": False,
        "sourceIntegrity": chain,
        "jobCounts": jobs_summary,
        "workerCounts": workers_summary,
        "jobs": jobs,
        "workers": workers,
        "warnings": [
            "Reported DONE is a database status, not independently verified task effect.",
            "Registered ONLINE is not a live signed heartbeat or device attestation.",
            "Local hash chain integrity does not prove genuine external execution.",
            "No Nexus MCP job creation, dispatch or receipt acceptance is implied.",
        ],
    }
