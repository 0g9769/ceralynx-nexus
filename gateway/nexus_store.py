"""KERNEL+ Execution Nexus read-only observation store.

ZERO_SPEND: Python stdlib and SQLite only. No dispatch, no job advancement,
no network calls, no implicit signer/trust/lease acceptance.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sqlite3
import sys
from datetime import datetime, timezone, timedelta
from pathlib import Path
from urllib.parse import urlparse

SCHEMA = "kernel-source-snapshot/v1"
MAX_BYTES = 512 * 1024
KINDS = {"repository", "workflow-run", "device", "nexus-state"}
STATUSES = {"observed", "success", "failure", "online", "offline", "empty"}
SOURCES = {"connected-tool", "github-rest", "self-hosted-adapter"}
ID = re.compile(r"^[a-z0-9][a-z0-9._:-]{2,119}$", re.I)


def canonical(obj: object) -> bytes:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False).encode("utf-8")


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def utc(timestamp: str) -> datetime:
    if not isinstance(timestamp, str):
        raise ValueError("Timestamp must be text")
    try:
        time = datetime.fromisoformat(timestamp.replace("Z", "+00:00"))
    except ValueError as err:
        raise ValueError("Invalid timestamp") from err
    if not time.tzinfo or time.utcoffset() is None:
        raise ValueError("Timestamp must have a UTC offset")
    return time.astimezone(timezone.utc)


def valid_url(raw: str) -> bool:
    if not isinstance(raw, str) or len(raw) > 500:
        return False
    if not raw:
        return True
    try:
        u = urlparse(raw)
        return u.scheme == "https" and bool(u.netloc) and not u.username and not u.password and not u.fragment
    except ValueError:
        return False


def validate(obj: object, *, clock: datetime | None = None) -> dict:
    if not isinstance(obj, dict):
        raise ValueError("Snapshot must be an object")
    if obj.get("schema") != SCHEMA or obj.get("policy") != "ZERO_SPEND" or obj.get("mode") != "read-only-observations":
        raise ValueError("Unsupported schema, policy, or mode")
    sid = obj.get("id")
    if not isinstance(sid, str) or not ID.fullmatch(sid):
        raise ValueError("Invalid snapshot id")
    now = clock or datetime.now(timezone.utc)
    created = utc(obj.get("collectedAt"))
    if created > now + timedelta(minutes=5):
        raise ValueError("Future-dated snapshot")
    sources, records = obj.get("sources"), obj.get("observations")
    if not isinstance(sources, list) or not 1 <= len(sources) <= 50:
        raise ValueError("Source count outside bounds")
    if not isinstance(records, list) or not 1 <= len(records) <= 500:
        raise ValueError("Observation count outside bounds")
    source_ids = set()
    for src in sources:
        if not isinstance(src, dict) or not isinstance(src.get("id"), str) or not ID.fullmatch(src["id"]):
            raise ValueError("Invalid source identity")
        if src["id"] in source_ids:
            raise ValueError("Duplicate source identity")
        source_ids.add(src["id"])
        if src.get("kind") not in SOURCES or not isinstance(src.get("label"), str) or not 2 <= len(src["label"]) <= 200:
            raise ValueError("Invalid source metadata")
        if not valid_url(src.get("url")):
            raise ValueError("Invalid source URL")
    record_ids = set()
    for record in records:
        if not isinstance(record, dict) or not isinstance(record.get("id"), str) or not ID.fullmatch(record["id"]):
            raise ValueError("Invalid observation identity")
        if record["id"] in record_ids:
            raise ValueError("Duplicate observation identity")
        record_ids.add(record["id"])
        if record.get("source") not in source_ids or record.get("kind") not in KINDS or record.get("status") not in STATUSES:
            raise ValueError("Unknown source, kind or status")
        if record.get("verification") != "source-observation-only":
            raise ValueError("Observation must remain unverified")
        for field in ("label", "detail", "externalId", "reference"):
            value = record.get(field)
            if not isinstance(value, str) or len(value) > (2000 if field == "detail" else 500):
                raise ValueError("Invalid observation field: " + field)
        if not valid_url(record["reference"]):
            raise ValueError("Invalid observation reference")
        if utc(record.get("observedAt")) > now + timedelta(minutes=5):
            raise ValueError("Future-dated observation")
    return obj


def read_snapshot(path: Path) -> dict:
    if path.stat().st_size > MAX_BYTES:
        raise ValueError("Snapshot exceeds 512 KiB")
    obj = json.loads(path.read_text(encoding="utf-8"))
    return validate(obj)


def open_db(path: Path) -> sqlite3.Connection:
    path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(str(path), timeout=10)
    connection.execute("PRAGMA foreign_keys=ON")
    connection.executescript("""
    CREATE TABLE IF NOT EXISTS snapshots (
      snapshot_id TEXT PRIMARY KEY,
      snapshot_sha256 TEXT NOT NULL,
      collected_at TEXT NOT NULL,
      raw_json TEXT NOT NULL,
      inserted_at TEXT NOT NULL
    );
    CREATE TABLE IF NOT EXISTS events (
      sequence INTEGER PRIMARY KEY AUTOINCREMENT,
      prev_sha256 TEXT NOT NULL,
      event_sha256 TEXT NOT NULL,
      event_json TEXT NOT NULL
    );
    CREATE INDEX IF NOT EXISTS idx_collected_at ON snapshots(collected_at);
    """)
    connection.commit()
    return connection


def ingest(conn: sqlite3.Connection, snapshot: dict) -> tuple[str, str]:
    validate(snapshot)
    payload = canonical(snapshot)
    sha = digest(payload)
    conn.execute("BEGIN IMMEDIATE")
    try:
        existing = conn.execute("SELECT snapshot_sha256 FROM snapshots WHERE snapshot_id=?", (snapshot["id"],)).fetchone()
        if existing:
            if existing[0] != sha:
                raise ValueError("Snapshot ID has conflicting content")
            conn.commit()
            return "unchanged", sha
        when = datetime.now(timezone.utc).isoformat()
        conn.execute("INSERT INTO snapshots VALUES (?,?,?,?,?)", (snapshot["id"], sha, snapshot["collectedAt"], payload.decode(), when))
        previous = conn.execute("SELECT event_sha256 FROM events ORDER BY sequence DESC LIMIT 1").fetchone()
        prev = previous[0] if previous else "0" * 64
        event = {"kind": "source-snapshot-ingested", "id": snapshot["id"], "snapshotSha256": sha, "count": len(snapshot["observations"]), "time": when}
        event_json = canonical(event).decode()
        event_sha = digest((prev + "\n" + event_json).encode())
        conn.execute("INSERT INTO events(prev_sha256,event_sha256,event_json) VALUES(?,?,?)", (prev, event_sha, event_json))
        conn.commit()
        return "inserted", sha
    except BaseException:
        conn.rollback()
        raise


def verify(conn: sqlite3.Connection) -> dict:
    prev = "0" * 64
    event_count = 0
    for (seq, parent, signature, raw) in conn.execute("SELECT sequence,prev_sha256,event_sha256,event_json FROM events ORDER BY sequence"):
        if parent != prev or digest((parent + "\n" + raw).encode()) != signature:
            raise ValueError(f"Event chain corrupted at sequence {seq}")
        event = json.loads(raw)
        row = conn.execute("SELECT snapshot_sha256 FROM snapshots WHERE snapshot_id=?", (event["id"],)).fetchone()
        if not row or row[0] != event["snapshotSha256"]:
            raise ValueError(f"Missing or changed snapshot for event {seq}")
        prev = signature
        event_count += 1
    count = 0
    for sid, sha, raw in conn.execute("SELECT snapshot_id,snapshot_sha256,raw_json FROM snapshots"):
        obj = json.loads(raw)
        if obj.get("id") != sid or digest(canonical(obj)) != sha:
            raise ValueError("Snapshot payload altered: " + sid)
        validate(obj)
        count += 1
    if count != event_count:
        raise ValueError("Snapshot/event count discrepancy")
    return {"verified": True, "snapshots": count, "events": event_count, "eventHeadSha256": prev, "independentVerification": False}


def export_latest(conn: sqlite3.Connection) -> dict:
    row = conn.execute("SELECT raw_json FROM snapshots ORDER BY collected_at DESC,snapshot_id DESC LIMIT 1").fetchone()
    if not row:
        raise ValueError("No snapshots available")
    return json.loads(row[0])


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("init", "ingest", "verify", "export"))
    parser.add_argument("--db", type=Path, default=Path("./nexus-observations.sqlite3"))
    parser.add_argument("--snapshot", type=Path)
    parser.add_argument("--out", type=Path)
    args = parser.parse_args(argv)
    try:
        conn = open_db(args.db)
        if args.action == "init":
            result = {"initialised": True, "db": str(args.db)}
        elif args.action == "ingest":
            if not args.snapshot:
                parser.error("ingest requires --snapshot")
            status, sha = ingest(conn, read_snapshot(args.snapshot))
            result = {"status": status, "snapshotSha256": sha, "verified": verify(conn)}
        elif args.action == "verify":
            result = verify(conn)
        else:
            data = export_latest(conn)
            if args.out:
                args.out.write_bytes(canonical(data) + b"\n")
                result = {"exported": str(args.out), "sha256": digest(canonical(data))}
            else:
                print(json.dumps(data, indent=2))
                return 0
        print(json.dumps(result, sort_keys=True))
        return 0
    except (OSError, ValueError, json.JSONDecodeError, sqlite3.Error) as exc:
        print(json.dumps({"error": str(exc)}), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
