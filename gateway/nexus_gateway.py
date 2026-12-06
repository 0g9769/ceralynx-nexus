
"""KERNEL+ Nexus v4 local-only operator data gateway.

ZERO_SPEND stdlib SQLite service: explicit bearer session, optimistic revisions,
immutable local receipts, no remote fleet dispatch, no outbound network calls.
Not a multi-tenant production service or an authority to control devices.

Operator Fabric v0.1: a shared operator registry (registration, presence,
capability manifests), a hash-chained message ledger (operator identity,
heartbeat, job assignment, capability update, handover, review request,
execution receipt, fleet status), handover packets and review requests.
The gateway stays the job execution authority; the Fabric is the
coordination surface, never a second Nexus.

v1.2 (2026-12-04): cheap /api/v1/ping liveness probe (auth only, no DB
access) and a throttled runtime mirror sync in dispatch_state (/health
re-reads the factory runtime DB at most once a minute; /jobs and
dispatch/claim still sync fresh). /health response shape unchanged.
"""
from __future__ import annotations

import argparse
from contextlib import contextmanager
import hashlib
import hmac
import json
import os
import re
import secrets
import sqlite3
import threading
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse
from nexus_local_collector import read_local_head, SourceUnavailable
from nexus_unification import build_projection, ProjectionError
from nexus_runtime_projection import project_runtime, RuntimeProjectionError
from nexus_logical_projection import project_logical_fleet

HERE = Path(__file__).resolve().parent
MAX_BODY = 2 * 1024 * 1024
WORKER_FRESH_SECONDS = 1800  # Two worker cycles (900s each); older heartbeats are stale.
HEALTH_RUNTIME_SYNC_MIN_SECONDS = 60.0  # v1.2: /health re-reads the factory runtime DB at most once a minute; /jobs and dispatch/claim always sync fresh.
_STARTED_MONOTONIC = time.monotonic()  # v1.2: process start, for the cheap /ping liveness probe.
DISPATCH_LEASE_SECONDS = 1800  # 30 minutes: the worker loop cadence is 900s, so the lease must cover a full cadence plus execution time.
FABRIC_OPERATOR_FRESH_SECONDS = 3600  # Conversational operators check in far less often than the 900s worker loop.
FABRIC_OPERATOR_STATUSES = {"online", "offline", "unknown"}
FABRIC_SYSTEM_ACTORS = {"nexus"}  # The gateway itself as a message/handover/review endpoint.
FABRIC_MESSAGE_KINDS = {
    "operator_identity", "heartbeat", "job_assignment", "capability_update",
    "handover", "review_request", "execution_receipt", "fleet_status", "note",
}
ALLOWED_ASSETS = {
    "/", "/index.html", "/manifest.webmanifest", "/sw.js",
    "/assets/nexus.css", "/assets/app.js", "/assets/seed.js", "/assets/migration.js",
    "/assets/icon.svg", "/assets/site_parity.js",
}
TYPES = {
    ".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8", ".svg": "image/svg+xml",
    ".webmanifest": "application/manifest+json", ".json": "application/json; charset=utf-8",
}


def iso_utc() -> str:
    return datetime.now(timezone.utc).isoformat()


def stable_json(value: object) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def digest(value: object) -> str:
    return hashlib.sha256(stable_json(value).encode("utf-8")).hexdigest()


class GateError(ValueError):
    pass


def validate_state(payload: object) -> dict:
    if not isinstance(payload, dict) or payload.get("schema") != "kernel-nexus-studio/v4":
        raise GateError("Unsupported workspace schema")
    if payload.get("policy") != "ZERO_SPEND":
        raise GateError("ZERO_SPEND marker is required")
    revision = payload.get("revision")
    if type(revision) is not int or revision < 0:
        raise GateError("Workspace revision must be a nonnegative integer")
    for key in ("siteRecords", "capabilities", "upgrades", "objectives", "plans", "decisions", "events", "observations", "sources", "snapshots"):
        if not isinstance(payload.get(key), list):
            raise GateError(f"Missing bounded list: {key}")
    if len(payload["siteRecords"]) > 1000 or len(payload["plans"]) > 2000 or len(payload["objectives"]) > 2000 or len(payload["events"]) > 1000 or len(payload["observations"]) > 1000:
        raise GateError("Records exceeded allowed bounds")
    def walk(obj: object, level: int = 0) -> None:
        if level > 16:
            raise GateError("Nested payload too deep")
        if isinstance(obj, dict):
            for k, value in obj.items():
                if not isinstance(k, str) or len(k) > 160:
                    raise GateError("Invalid field")
                key = k.lower()
                if key in {"password", "secret", "access_token", "refresh_token", "private_key", "authorization", "apikey", "api_key", "bearer_token"}:
                    raise GateError("Credentials cannot be stored in a workspace")
                if key in {"dispatchauthorized", "executeauthorised", "retirementapproved", "contactauthorised"} and value is True:
                    raise GateError("Operator draft cannot grant external authority")
                if key in {"independentlyverified", "verified"} and value is True:
                    raise GateError("Operator draft cannot assert independent verification")
                if key in {"stage", "status"} and isinstance(value, str) and value.lower() in {"enabled", "independently verified", "retired", "production", "deployed", "contacted", "converted"}:
                    raise GateError("Operator draft cannot claim an external protected transition")
                walk(value, level + 1)
        elif isinstance(obj, list):
            if len(obj) > 3000:
                raise GateError("Too many nested entries")
            for value in obj:
                walk(value, level + 1)
        elif isinstance(obj, str) and len(obj) > 20000:
            raise GateError("Text value exceeds bound")
    walk(payload)
    return payload


def validate_worker(payload: object) -> dict:
    """Validate a worker registration payload; raises GateError on bad input."""
    if not isinstance(payload, dict):
        raise GateError("Worker payload must be an object")
    worker_id = payload.get("id")
    if (not isinstance(worker_id, str) or not worker_id or len(worker_id) > 80
            or any(ch not in "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-_" for ch in worker_id)):
        raise GateError("Invalid worker id")
    lane = payload.get("lane")
    if not isinstance(lane, str) or not 1 <= len(lane) <= 40:
        raise GateError("Invalid worker lane")
    host = payload.get("host")
    if not isinstance(host, str) or not 1 <= len(host) <= 80:
        raise GateError("Invalid worker host")
    status = payload.get("status", "IDLE")
    if status not in {"IDLE", "BUSY", "OFFLINE"}:
        raise GateError("Invalid worker status")
    caps = payload.get("capabilities", [])
    if (not isinstance(caps, list) or len(caps) > 50
            or any(not isinstance(c, str) or not 1 <= len(c) <= 40 for c in caps)):
        raise GateError("Invalid worker capabilities")
    mem = payload.get("available_memory_mb")
    if type(mem) is not int or mem < 0:
        raise GateError("Invalid available_memory_mb")
    pid = payload.get("pid")
    if pid is not None and (type(pid) is not int or pid <= 0):
        raise GateError("Invalid worker pid")
    return {"id": worker_id, "lane": lane, "host": host, "status": status,
            "capabilities": caps, "available_memory_mb": mem, "pid": pid}


def _reject_forbidden_keys(obj: dict, what: str) -> None:
    """Reject credential or authority-claim keys in Fabric payloads."""
    for key in obj:
        k = key.lower() if isinstance(key, str) else ""
        if k in {"password", "secret", "access_token", "refresh_token", "private_key", "authorization", "apikey", "api_key", "bearer_token"}:
            raise GateError(f"Credentials cannot be stored in {what}")
        if k in {"dispatchauthorized", "executeauthorised", "retirementapproved", "contactauthorised"} and obj[key] is True:
            raise GateError(f"{what} cannot grant external authority")


def validate_operator(payload: object) -> dict:
    """Validate an operator registration payload; raises GateError on bad input."""
    if not isinstance(payload, dict):
        raise GateError("Operator payload must be an object")
    operator_id = payload.get("id")
    if (not isinstance(operator_id, str) or not operator_id or len(operator_id) > 80
            or any(ch not in "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-_" for ch in operator_id)):
        raise GateError("Invalid operator id")
    display_name = payload.get("display_name", operator_id)
    if not isinstance(display_name, str) or not 1 <= len(display_name) <= 80:
        raise GateError("Invalid operator display_name")
    role = payload.get("role")
    if not isinstance(role, str) or not 1 <= len(role) <= 80:
        raise GateError("Invalid operator role")
    kind = payload.get("kind")
    if not isinstance(kind, str) or not 1 <= len(kind) <= 80:
        raise GateError("Invalid operator kind")
    caps = payload.get("capabilities", [])
    if (not isinstance(caps, list) or len(caps) > 100
            or any(not isinstance(c, str) or not 1 <= len(c) <= 80 for c in caps)):
        raise GateError("Invalid operator capabilities")
    status = payload.get("status", "unknown")
    if status not in FABRIC_OPERATOR_STATUSES:
        raise GateError("Invalid operator status")
    detail = payload.get("detail", {})
    if not isinstance(detail, dict) or len(stable_json(detail)) > 16 * 1024:
        raise GateError("Invalid operator detail")
    _reject_forbidden_keys(detail, "Operator detail")
    return {"id": operator_id, "display_name": display_name, "role": role, "kind": kind,
            "capabilities": caps, "status": status, "detail": detail}


def _validate_fabric_actor(value: object, label: str) -> str:
    if not isinstance(value, str) or not value or len(value) > 80:
        raise GateError(f"Invalid fabric {label}")
    return value


def validate_fabric_message(payload: object) -> dict:
    """Validate a Fabric message payload; raises GateError on bad input."""
    if not isinstance(payload, dict):
        raise GateError("Fabric message must be an object")
    kind = payload.get("kind")
    if kind not in FABRIC_MESSAGE_KINDS:
        raise GateError("Invalid fabric message kind")
    sender = _validate_fabric_actor(payload.get("sender"), "sender")
    recipient = _validate_fabric_actor(payload.get("recipient"), "recipient")
    subject = payload.get("subject", "")
    if not isinstance(subject, str) or len(subject) > 200:
        raise GateError("Invalid fabric message subject")
    body = payload.get("body", {})
    if not isinstance(body, dict) or len(stable_json(body)) > 100 * 1024:
        raise GateError("Invalid fabric message body")
    _reject_forbidden_keys(body, "Fabric message body")
    return {"kind": kind, "sender": sender, "recipient": recipient, "subject": subject, "body": body}


def validate_handover(payload: object) -> dict:
    """Validate a handover packet payload; raises GateError on bad input."""
    if not isinstance(payload, dict):
        raise GateError("Handover must be an object")
    sender = _validate_fabric_actor(payload.get("sender"), "sender")
    recipient = _validate_fabric_actor(payload.get("recipient"), "recipient")
    context = payload.get("context", "")
    if not isinstance(context, str) or len(context) > 200:
        raise GateError("Invalid handover context")
    summary = payload.get("summary")
    if not isinstance(summary, str) or not 1 <= len(summary) <= 2000:
        raise GateError("Invalid handover summary")
    open_items = payload.get("open_items", [])
    if (not isinstance(open_items, list) or len(open_items) > 100
            or any(not isinstance(i, str) or not 1 <= len(i) <= 200 for i in open_items)):
        raise GateError("Invalid handover open_items")
    evidence_refs = payload.get("evidence_refs", [])
    if (not isinstance(evidence_refs, list) or len(evidence_refs) > 100
            or any(not isinstance(e, str) or not 1 <= len(e) <= 200 for e in evidence_refs)):
        raise GateError("Invalid handover evidence_refs")
    body = payload.get("body", {})
    if not isinstance(body, dict) or len(stable_json(body)) > 100 * 1024:
        raise GateError("Invalid handover body")
    _reject_forbidden_keys(body, "Handover body")
    return {"sender": sender, "recipient": recipient, "context": context, "summary": summary,
            "open_items": open_items, "evidence_refs": evidence_refs, "body": body}


def validate_review(payload: object) -> dict:
    """Validate a review-request payload; raises GateError on bad input."""
    if not isinstance(payload, dict):
        raise GateError("Review request must be an object")
    requester = _validate_fabric_actor(payload.get("requester"), "requester")
    reviewer = _validate_fabric_actor(payload.get("reviewer"), "reviewer")
    subject = payload.get("subject")
    if not isinstance(subject, str) or not 1 <= len(subject) <= 200:
        raise GateError("Invalid review subject")
    detail = payload.get("detail", "")
    if not isinstance(detail, str) or len(detail) > 4000:
        raise GateError("Invalid review detail")
    return {"requester": requester, "reviewer": reviewer, "subject": subject, "detail": detail}


class WorkspaceStore:
    """Durable SQLite store with CAS writes and separate local receipt chain."""

    def __init__(self, path: Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._last_runtime_sync_at = 0.0  # v1.2: monotonic timestamp of the last runtime mirror sync (in-memory only).
        with self._open() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS workspaces (
                    id TEXT PRIMARY KEY, revision INTEGER NOT NULL,
                    body TEXT NOT NULL, sha256 TEXT NOT NULL, updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS local_events (
                    seq INTEGER PRIMARY KEY AUTOINCREMENT,
                    at TEXT NOT NULL, action TEXT NOT NULL,
                    revision INTEGER NOT NULL, state_sha256 TEXT NOT NULL,
                    prior_hash TEXT NOT NULL, event_hash TEXT NOT NULL
                );
                CREATE UNIQUE INDEX IF NOT EXISTS idx_local_events_revision ON local_events(revision);
                CREATE TABLE IF NOT EXISTS dispatch_workers (
                    id TEXT PRIMARY KEY, lane TEXT NOT NULL, host TEXT NOT NULL,
                    pid INTEGER, status TEXT NOT NULL, capabilities TEXT NOT NULL,
                    available_memory_mb INTEGER NOT NULL, last_seen TEXT NOT NULL,
                    registered_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS dispatch_jobs (
                    job_id TEXT PRIMARY KEY, gate TEXT NOT NULL, handler TEXT NOT NULL,
                    priority INTEGER NOT NULL, deps TEXT NOT NULL,
                    status TEXT NOT NULL, attempts INTEGER NOT NULL,
                    result_sha TEXT, error TEXT, lease_until REAL, owner TEXT,
                    source TEXT NOT NULL, updated TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS dispatch_events (
                    seq INTEGER PRIMARY KEY AUTOINCREMENT,
                    at TEXT NOT NULL, job_id TEXT, worker_id TEXT,
                    action TEXT NOT NULL, detail TEXT NOT NULL,
                    prior_hash TEXT NOT NULL, event_hash TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS fabric_operators (
                    id TEXT PRIMARY KEY, display_name TEXT NOT NULL, role TEXT NOT NULL,
                    kind TEXT NOT NULL, capabilities TEXT NOT NULL, status TEXT NOT NULL,
                    detail TEXT NOT NULL, last_seen TEXT NOT NULL, registered_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS fabric_messages (
                    seq INTEGER PRIMARY KEY AUTOINCREMENT,
                    message_id TEXT NOT NULL UNIQUE, at TEXT NOT NULL, kind TEXT NOT NULL,
                    sender TEXT NOT NULL, recipient TEXT NOT NULL, subject TEXT NOT NULL,
                    body TEXT NOT NULL, status TEXT NOT NULL,
                    prior_hash TEXT NOT NULL, event_hash TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS fabric_handovers (
                    handover_id TEXT PRIMARY KEY, at TEXT NOT NULL, sender TEXT NOT NULL,
                    recipient TEXT NOT NULL, context TEXT NOT NULL, summary TEXT NOT NULL,
                    open_items TEXT NOT NULL, evidence_refs TEXT NOT NULL, status TEXT NOT NULL,
                    body TEXT NOT NULL, updated TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS fabric_reviews (
                    review_id TEXT PRIMARY KEY, at TEXT NOT NULL, requester TEXT NOT NULL,
                    reviewer TEXT NOT NULL, subject TEXT NOT NULL, detail TEXT NOT NULL,
                    status TEXT NOT NULL, resolution TEXT, resolved_at TEXT
                );
            """)

    @contextmanager
    def _open(self):
        db = sqlite3.connect(self.path, timeout=8.0)
        try:
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA busy_timeout=8000")
            db.execute("PRAGMA journal_mode=WAL")
            db.execute("PRAGMA foreign_keys=ON")
            with db:
                yield db
        finally:
            db.close()

    def read(self) -> dict | None:
        with self._lock, self._open() as db:
            row = db.execute("SELECT revision,body,sha256,updated_at FROM workspaces WHERE id='local-operator'").fetchone()
            if row is None:
                return None
            value = json.loads(row["body"])
            if digest(value) != row["sha256"] or value.get("revision") != row["revision"]:
                raise GateError("Workspace digest or revision mismatch")
            return {"workspace": value, "revision": row["revision"], "sha256": row["sha256"], "updatedAt": row["updated_at"]}

    def put(self, state: object, expected_revision: int) -> dict:
        payload = validate_state(state)
        if type(expected_revision) is not int or expected_revision < 0:
            raise GateError("Expected revision required")
        with self._lock, self._open() as db:
            db.execute("BEGIN IMMEDIATE")
            old = db.execute("SELECT revision,sha256 FROM workspaces WHERE id='local-operator'").fetchone()
            current = old["revision"] if old else 0
            if current != expected_revision:
                db.rollback()
                raise GateError(f"REVISION_CONFLICT expected={expected_revision} actual={current}")
            if payload["revision"] != current + 1:
                db.rollback()
                raise GateError("New workspace revision must advance exactly one step")
            sha = digest(payload)
            updated = iso_utc()
            old_event = db.execute("SELECT event_hash FROM local_events ORDER BY seq DESC LIMIT 1").fetchone()
            prior = old_event["event_hash"] if old_event else "0" * 64
            event = {"at": updated, "action": "operator.snapshot.write", "revision": payload["revision"], "state_sha256": sha, "prior_hash": prior}
            event_hash = digest(event)
            db.execute("INSERT INTO workspaces(id,revision,body,sha256,updated_at) VALUES('local-operator',?,?,?,?) ON CONFLICT(id) DO UPDATE SET revision=excluded.revision,body=excluded.body,sha256=excluded.sha256,updated_at=excluded.updated_at", (payload["revision"], stable_json(payload), sha, updated))
            db.execute("INSERT INTO local_events(at,action,revision,state_sha256,prior_hash,event_hash) VALUES(?,?,?,?,?,?)", (updated, event["action"], payload["revision"], sha, prior, event_hash))
            db.commit()
            return {"revision": payload["revision"], "sha256": sha, "updatedAt": updated, "eventHash": event_hash}

    def events(self) -> list[dict]:
        with self._open() as db:
            rows = db.execute("SELECT seq,at,action,revision,state_sha256,prior_hash,event_hash FROM local_events ORDER BY seq DESC LIMIT 200").fetchall()
            return [dict(row) for row in rows]

    def verify(self) -> dict:
        with self._lock, self._open() as db:
            rows = db.execute("SELECT seq,at,action,revision,state_sha256,prior_hash,event_hash FROM local_events ORDER BY seq").fetchall()
            prev = "0" * 64
            for row in rows:
                entry = dict(row)
                event = {k: entry[k] for k in ("at", "action", "revision", "state_sha256", "prior_hash")}
                if entry["prior_hash"] != prev or digest(event) != entry["event_hash"]:
                    return {"integrity": "FAIL", "seq": entry["seq"]}
                prev = entry["event_hash"]
            try:
                saved = self.read()
            except GateError as err:
                return {"integrity": "FAIL", "error": str(err)}
            if saved is not None and not rows:
                return {"integrity": "FAIL", "error": "Workspace exists but audit chain is missing"}
            if rows and saved is None:
                return {"integrity": "FAIL", "error": "Audit events exist without current workspace"}
            for idx, row in enumerate(rows, start=1):
                if row["revision"] != idx:
                    return {"integrity": "FAIL", "error": "Audit revisions missing or non-contiguous"}
            if saved is not None and rows and (
                saved["sha256"] != rows[-1]["state_sha256"]
                or saved["revision"] != rows[-1]["revision"]
            ):
                return {"integrity": "FAIL", "error": "Latest state not represented by audit chain"}
            return {"integrity": "PASS", "events": len(rows), "revision": saved["revision"] if saved else 0}

    def dispatch_event(self, job_id, worker_id, action, detail) -> dict:
        """Append a hash-chained dispatch audit event (separate from local_events)."""
        with self._lock, self._open() as db:
            updated = iso_utc()
            old = db.execute("SELECT event_hash FROM dispatch_events ORDER BY seq DESC LIMIT 1").fetchone()
            prior = old["event_hash"] if old else "0" * 64
            event = {"at": updated, "job_id": job_id, "worker_id": worker_id, "action": action, "detail": detail, "prior_hash": prior}
            event_hash = digest(event)
            cur = db.execute("INSERT INTO dispatch_events(at,job_id,worker_id,action,detail,prior_hash,event_hash) VALUES(?,?,?,?,?,?,?)", (updated, job_id, worker_id, action, detail, prior, event_hash))
            db.commit()
            return {"seq": cur.lastrowid, "eventHash": event_hash, "at": updated}

    def verify_dispatch(self) -> dict:
        with self._lock, self._open() as db:
            rows = db.execute("SELECT seq,at,job_id,worker_id,action,detail,prior_hash,event_hash FROM dispatch_events ORDER BY seq").fetchall()
            prev = "0" * 64
            for row in rows:
                entry = dict(row)
                event = {k: entry[k] for k in ("at", "job_id", "worker_id", "action", "detail", "prior_hash")}
                if entry["prior_hash"] != prev or digest(event) != entry["event_hash"]:
                    return {"integrity": "FAIL", "seq": entry["seq"]}
                prev = entry["event_hash"]
            return {"integrity": "PASS", "events": len(rows)}

    def register_worker(self, payload: object) -> dict:
        worker = validate_worker(payload)
        now = iso_utc()
        with self._lock, self._open() as db:
            db.execute("INSERT INTO dispatch_workers(id,lane,host,pid,status,capabilities,available_memory_mb,last_seen,registered_at) VALUES(?,?,?,?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET lane=excluded.lane,host=excluded.host,pid=excluded.pid,status=excluded.status,capabilities=excluded.capabilities,available_memory_mb=excluded.available_memory_mb,last_seen=excluded.last_seen",
                       (worker["id"], worker["lane"], worker["host"], worker["pid"], worker["status"], stable_json(worker["capabilities"]), worker["available_memory_mb"], now, now))
            db.commit()
        return self.get_worker(worker["id"])

    def get_worker(self, worker_id: str) -> dict | None:
        with self._open() as db:
            row = db.execute("SELECT * FROM dispatch_workers WHERE id=?", (worker_id,)).fetchone()
            return self._worker_dict(row) if row else None

    @staticmethod
    def _worker_dict(row) -> dict:
        worker = dict(row)
        worker["capabilities"] = json.loads(worker["capabilities"])
        return worker

    def heartbeat_worker(self, worker_id: str, available_memory_mb: int, status: str | None = None, pid: int | None = None) -> dict | None:
        if type(available_memory_mb) is not int or available_memory_mb < 0:
            raise GateError("Invalid available_memory_mb")
        if status is not None and status not in {"IDLE", "BUSY", "OFFLINE"}:
            raise GateError("Invalid worker status")
        if pid is not None and (type(pid) is not int or pid <= 0):
            raise GateError("Invalid worker pid")
        now = iso_utc()
        with self._lock, self._open() as db:
            row = db.execute("SELECT * FROM dispatch_workers WHERE id=?", (worker_id,)).fetchone()
            if row is None:
                return None
            db.execute("UPDATE dispatch_workers SET available_memory_mb=?,last_seen=? WHERE id=?", (available_memory_mb, now, worker_id))
            if status is not None:
                db.execute("UPDATE dispatch_workers SET status=? WHERE id=?", (status, worker_id))
            if pid is not None:
                db.execute("UPDATE dispatch_workers SET pid=? WHERE id=?", (pid, worker_id))
            db.commit()
        return self.get_worker(worker_id)

    def list_workers(self) -> list[dict]:
        with self._open() as db:
            rows = db.execute("SELECT * FROM dispatch_workers ORDER BY id").fetchall()
            return [self._worker_dict(row) for row in rows]

    def eligible_workers(self) -> list[dict]:
        """Registered workers with a fresh heartbeat; stale workers are ineligible."""
        now = datetime.now(timezone.utc)
        fresh = []
        for worker in self.list_workers():
            if worker["status"] == "OFFLINE":
                continue
            seen = datetime.fromisoformat(worker["last_seen"])
            if (now - seen).total_seconds() <= WORKER_FRESH_SECONDS:
                fresh.append(worker)
        return fresh

    def list_jobs(self) -> list[dict]:
        with self._open() as db:
            rows = db.execute("SELECT * FROM dispatch_jobs ORDER BY priority, job_id").fetchall()
            return [self._job_dict(row) for row in rows]

    @staticmethod
    def _job_dict(row) -> dict:
        job = dict(row)
        job["deps"] = json.loads(job["deps"])
        return job

    def sync_jobs_from_runtime(self, runtime_db: Path | None) -> dict:
        """Mirror commercial_jobs from the factory runtime DB (read-only source).
        Never clobbers a RUNNING row or a gateway-owned row."""
        if runtime_db is None:
            return {"synced": 0, "skipped": 0}
        src = sqlite3.connect(runtime_db, timeout=8.0)
        try:
            src.row_factory = sqlite3.Row
            rows = src.execute("SELECT job_id,gate,handler,priority,deps,status,attempts,result_sha,error,lease_until,owner,updated FROM commercial_jobs").fetchall()
        finally:
            src.close()
        synced = 0
        skipped = 0
        with self._lock, self._open() as db:
            for row in rows:
                existing = db.execute("SELECT source,status FROM dispatch_jobs WHERE job_id=?", (row["job_id"],)).fetchone()
                if existing is not None and (existing["source"] == "gateway" or existing["status"] == "RUNNING"):
                    skipped += 1
                    continue
                db.execute("INSERT INTO dispatch_jobs(job_id,gate,handler,priority,deps,status,attempts,result_sha,error,lease_until,owner,source,updated) VALUES(?,?,?,?,?,?,?,?,?,?,?,'runtime',?) ON CONFLICT(job_id) DO UPDATE SET gate=excluded.gate,handler=excluded.handler,priority=excluded.priority,deps=excluded.deps,status=excluded.status,attempts=excluded.attempts,result_sha=excluded.result_sha,error=excluded.error,lease_until=excluded.lease_until,owner=excluded.owner,updated=excluded.updated",
                           (row["job_id"], row["gate"], row["handler"], row["priority"], row["deps"], row["status"], row["attempts"], row["result_sha"], row["error"], row["lease_until"], row["owner"], row["updated"]))
                synced += 1
            db.commit()
        return {"synced": synced, "skipped": skipped}

    def sync_jobs_from_runtime_throttled(self, runtime_db: Path | None, min_interval_s: float = HEALTH_RUNTIME_SYNC_MIN_SECONDS) -> dict:
        """v1.2: runtime mirror sync for cheap callers (/health). Re-reads the
        factory runtime DB at most once per min_interval_s; between syncs the
        store's mirrored jobs are reused. /jobs and dispatch/claim still call
        sync_jobs_from_runtime() directly, so dispatch always sees fresh jobs.
        The slow runtime read runs without holding the store lock (same as the
        unthrottled call); the slot is claimed under the lock so concurrent
        callers skip instead of piling up. A failed sync re-arms the retry by
        resetting the timestamp, and the error still propagates (fail-closed).
        Never clobbers a RUNNING row or a gateway-owned row (same rule)."""
        if runtime_db is None:
            return {"synced": 0, "skipped": 0}
        with self._lock:
            if time.monotonic() - self._last_runtime_sync_at < min_interval_s:
                return {"synced": 0, "skipped": 0}
            self._last_runtime_sync_at = time.monotonic()
        try:
            return self.sync_jobs_from_runtime(runtime_db)
        except Exception:
            with self._lock:
                self._last_runtime_sync_at = 0.0
            raise

    def ready_jobs(self) -> list[dict]:
        jobs = self.list_jobs()
        accepted = {j["job_id"] for j in jobs if j["status"] == "ACCEPTED"}
        return [j for j in jobs if j["status"] == "READY" and all(d in accepted for d in j["deps"])]

    def get_dispatch_job(self, job_id: str) -> dict | None:
        with self._open() as db:
            row = db.execute("SELECT * FROM dispatch_jobs WHERE job_id=?", (job_id,)).fetchone()
            return self._job_dict(row) if row else None

    def dispatch_job(self, job_id: str, worker_id: str | None = None) -> dict:
        """Operator dispatch: mark a READY job RUNNING under a 1800s (30-minute) lease.
        Worker selection prefers the eligible worker with the most available
        memory; an explicit worker_id pins that worker instead. The row
        becomes gateway-owned so the runtime mirror sync never overwrites it.
        """
        now = time.time()
        with self._lock, self._open() as db:
            db.execute("BEGIN IMMEDIATE")
            job = db.execute("SELECT * FROM dispatch_jobs WHERE job_id=?", (job_id,)).fetchone()
            if job is None:
                raise GateError("Unknown job")
            if job["status"] != "READY":
                raise GateError(f"Job not READY, found {job['status']}")
            deps = json.loads(job["deps"])
            if deps:
                accepted = {r[0] for r in db.execute("SELECT job_id FROM dispatch_jobs WHERE status='ACCEPTED' AND job_id IN (" + ",".join("?" * len(deps)) + ")", deps).fetchall()}
                if set(deps) - accepted:
                    raise GateError("Job dependencies not ACCEPTED")
            workers = self.eligible_workers()
            if not workers:
                raise GateError("NO_ELIGIBLE_WORKER")
            if worker_id is not None:
                picked = next((w for w in workers if w["id"] == worker_id), None)
                if picked is None:
                    raise GateError("Named worker is not eligible")
            else:
                picked = max(workers, key=lambda w: w["available_memory_mb"])
            owner = picked["id"]
            db.execute("UPDATE dispatch_jobs SET status='RUNNING',attempts=attempts+1,owner=?,lease_until=?,source='gateway',updated=? WHERE job_id=? AND status='READY'",
                       (owner, now + DISPATCH_LEASE_SECONDS, iso_utc(), job_id))
            db.commit()
        self.dispatch_event(job_id, owner, "dispatched", f"lease {DISPATCH_LEASE_SECONDS}s")
        return self.get_dispatch_job(job_id)

    def requeue_job(self, job_id: str) -> dict | None:
        """Operator requeue: return an ACCEPTED job to READY for a fresh
        dispatch cycle. Deliberate operator action only, never automatic.
        Clears the lease, owner, result hash and error, and takes gateway
        ownership so the runtime mirror sync never overwrites the READY
        row. Returns None for an unknown job; raises GateError for any
        non-ACCEPTED row. The sync rule is unchanged: gateway-owned and
        RUNNING rows are never clobbered by the runtime mirror.
        """
        with self._lock, self._open() as db:
            db.execute("BEGIN IMMEDIATE")
            job = db.execute("SELECT * FROM dispatch_jobs WHERE job_id=?", (job_id,)).fetchone()
            if job is None:
                return None
            if job["status"] != "ACCEPTED":
                raise GateError(f"Job not ACCEPTED, found {job['status']}")
            db.execute("UPDATE dispatch_jobs SET status='READY',lease_until=NULL,owner=NULL,result_sha=NULL,error=NULL,source='gateway',updated=? WHERE job_id=? AND status='ACCEPTED'",
                       (iso_utc(), job_id))
            db.commit()
        self.dispatch_event(job_id, None, "requeued", "operator requeue")
        return self.get_dispatch_job(job_id)

    def claim_next(self, worker_id: str) -> dict | None:
        """Atomic worker-pull claim: the named eligible worker takes the next
        READY job (priority order) whose deps are ACCEPTED. Same BEGIN
        IMMEDIATE semantics as the local dispatcher; expired leases recover
        to READY first. Returns None when no job is claimable."""
        now = time.time()
        with self._lock, self._open() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT * FROM dispatch_workers WHERE id=?", (worker_id,)).fetchone()
            if row is None:
                raise GateError("Unknown worker")
            worker = self._worker_dict(row)
            if worker["status"] == "OFFLINE":
                raise GateError("Worker is OFFLINE")
            seen = datetime.fromisoformat(worker["last_seen"])
            if (datetime.now(timezone.utc) - seen).total_seconds() > WORKER_FRESH_SECONDS:
                raise GateError("Worker heartbeat is stale")
            db.execute("UPDATE dispatch_jobs SET status='READY',owner=NULL,lease_until=NULL,error='recovered expired lease',updated=? WHERE status='RUNNING' AND lease_until<=?", (iso_utc(), now))
            jobs = db.execute("SELECT * FROM dispatch_jobs WHERE status='READY' ORDER BY priority, job_id").fetchall()
            accepted = {r[0] for r in db.execute("SELECT job_id FROM dispatch_jobs WHERE status='ACCEPTED'").fetchall()}
            picked = None
            for candidate in jobs:
                if all(d in accepted for d in json.loads(candidate["deps"])):
                    picked = candidate
                    break
            if picked is None:
                db.commit()
                return None
            db.execute("UPDATE dispatch_jobs SET status='RUNNING',attempts=attempts+1,owner=?,lease_until=?,source='gateway',updated=? WHERE job_id=? AND status='READY'",
                       (worker_id, now + DISPATCH_LEASE_SECONDS, iso_utc(), picked["job_id"]))
            db.commit()
            job_id = picked["job_id"]
        self.dispatch_event(job_id, worker_id, "claimed", f"lease {DISPATCH_LEASE_SECONDS}s")
        return self.get_dispatch_job(job_id)

    def receipt_job(self, job_id: str, result_sha: str | None, status: str, evidence: object = None, owner: str | None = None) -> dict:
        """Record an execution receipt. The gateway verifies the claim before
        marking ACCEPTED or BLOCKED: the job must be RUNNING under a live
        lease, the owner must match when the job has one, the result hash
        must be a 64-hex digest, and the evidence must be a bounded object
        carrying no credential or authority claim."""
        if not isinstance(result_sha, str) or not re.fullmatch(r"[0-9a-f]{64}", result_sha):
            raise GateError("Invalid result_sha")
        if status not in {"ACCEPTED", "BLOCKED", "READY"}:
            raise GateError("Invalid receipt status")
        if evidence is not None:
            if not isinstance(evidence, dict):
                raise GateError("Receipt evidence must be an object")
            if len(stable_json(evidence)) > 100 * 1024:
                raise GateError("Receipt evidence exceeds bound")
            for key in evidence:
                k = key.lower() if isinstance(key, str) else ""
                if k in {"password", "secret", "access_token", "refresh_token", "private_key", "authorization", "apikey", "api_key", "bearer_token"}:
                    raise GateError("Credentials cannot be stored in a receipt")
                if k in {"dispatchauthorized", "executeauthorised", "retirementapproved", "contactauthorised"} and evidence[key] is True:
                    raise GateError("Receipt cannot grant external authority")
        now = time.time()
        with self._lock, self._open() as db:
            db.execute("BEGIN IMMEDIATE")
            job = db.execute("SELECT * FROM dispatch_jobs WHERE job_id=?", (job_id,)).fetchone()
            if job is None:
                raise GateError("Unknown job")
            if job["status"] != "RUNNING":
                raise GateError(f"Job not RUNNING, found {job['status']}")
            if job["lease_until"] is not None and job["lease_until"] <= now:
                raise GateError("Lease expired; receipt rejected")
            if owner is not None and job["owner"] is not None and job["owner"] != owner:
                raise GateError("Receipt owner does not match lease owner")
            error = None
            if isinstance(evidence, dict) and isinstance(evidence.get("error"), str):
                error = evidence["error"][:400]
            db.execute("UPDATE dispatch_jobs SET status=?,result_sha=?,error=?,lease_until=NULL,owner=NULL,updated=? WHERE job_id=? AND status='RUNNING'",
                       (status, result_sha, error, iso_utc(), job_id))
            db.commit()
            final_owner = job["owner"]
        self.dispatch_event(job_id, final_owner, "receipt", status)
        return self.get_dispatch_job(job_id)

    # -- Operator Fabric v0.1 -------------------------------------------------
    # Shared operator registry, presence, capability manifests, a hash-chained
    # message ledger (the Evidence Ledger), handover packets and review
    # requests. The Fabric coordinates operators; it never dispatches jobs —
    # dispatch stays with dispatch_job / claim_next / receipt_job above.

    def register_operator(self, payload: object) -> dict:
        operator = validate_operator(payload)
        now = iso_utc()
        with self._lock, self._open() as db:
            db.execute("INSERT INTO fabric_operators(id,display_name,role,kind,capabilities,status,detail,last_seen,registered_at) VALUES(?,?,?,?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET display_name=excluded.display_name,role=excluded.role,kind=excluded.kind,capabilities=excluded.capabilities,status=excluded.status,detail=excluded.detail,last_seen=excluded.last_seen",
                       (operator["id"], operator["display_name"], operator["role"], operator["kind"], stable_json(operator["capabilities"]), operator["status"], stable_json(operator["detail"]), now, now))
            db.commit()
        return self.get_operator(operator["id"])

    def get_operator(self, operator_id: str) -> dict | None:
        with self._open() as db:
            row = db.execute("SELECT * FROM fabric_operators WHERE id=?", (operator_id,)).fetchone()
            return self._operator_dict(row) if row else None

    @staticmethod
    def _operator_dict(row) -> dict:
        operator = dict(row)
        operator["capabilities"] = json.loads(operator["capabilities"])
        operator["detail"] = json.loads(operator["detail"])
        return operator

    def operator_heartbeat(self, operator_id: str, status: str | None = None, capabilities: list | None = None) -> dict | None:
        if status is not None and status not in FABRIC_OPERATOR_STATUSES:
            raise GateError("Invalid operator status")
        if capabilities is not None and (not isinstance(capabilities, list) or len(capabilities) > 100
                or any(not isinstance(c, str) or not 1 <= len(c) <= 80 for c in capabilities)):
            raise GateError("Invalid operator capabilities")
        now = iso_utc()
        with self._lock, self._open() as db:
            row = db.execute("SELECT * FROM fabric_operators WHERE id=?", (operator_id,)).fetchone()
            if row is None:
                return None
            db.execute("UPDATE fabric_operators SET last_seen=? WHERE id=?", (now, operator_id))
            if status is not None:
                db.execute("UPDATE fabric_operators SET status=? WHERE id=?", (status, operator_id))
            if capabilities is not None:
                db.execute("UPDATE fabric_operators SET capabilities=? WHERE id=?", (stable_json(capabilities), operator_id))
            db.commit()
        return self.get_operator(operator_id)

    def list_operators(self) -> list[dict]:
        with self._open() as db:
            rows = db.execute("SELECT * FROM fabric_operators ORDER BY id").fetchall()
            return [self._operator_dict(row) for row in rows]

    def operator_presence(self) -> list[dict]:
        """Registered operators with a freshness flag. Conversational operators
        check in far less often than the 900s worker loop, so the window is 3600s."""
        now = datetime.now(timezone.utc)
        out = []
        for operator in self.list_operators():
            seen = datetime.fromisoformat(operator["last_seen"])
            operator["fresh"] = (now - seen).total_seconds() <= FABRIC_OPERATOR_FRESH_SECONDS
            out.append(operator)
        return out

    def _append_fabric_message(self, db, kind, sender, recipient, subject, body) -> dict:
        """Append one hash-chained ledger message inside an open transaction."""
        updated = iso_utc()
        old = db.execute("SELECT event_hash FROM fabric_messages ORDER BY seq DESC LIMIT 1").fetchone()
        prior = old["event_hash"] if old else "0" * 64
        message_id = "msg-" + secrets.token_hex(8)
        event = {"at": updated, "message_id": message_id, "kind": kind, "sender": sender,
                 "recipient": recipient, "subject": subject, "body": stable_json(body),
                 "status": "delivered", "prior_hash": prior}
        event_hash = digest(event)
        cur = db.execute("INSERT INTO fabric_messages(message_id,at,kind,sender,recipient,subject,body,status,prior_hash,event_hash) VALUES(?,?,?,?,?,?,?,?,?,?)",
                         (message_id, updated, kind, sender, recipient, subject, stable_json(body), "delivered", prior, event_hash))
        return {"seq": cur.lastrowid, "message_id": message_id, "at": updated, "kind": kind,
                "sender": sender, "recipient": recipient, "subject": subject, "body": body,
                "status": "delivered", "event_hash": event_hash}

    def send_fabric_message(self, payload: object) -> dict | None:
        """Append a validated Fabric message to the hash-chained ledger.
        Returns None when the sender or recipient is not a registered operator
        (or the system actor 'nexus')."""
        msg = validate_fabric_message(payload)
        with self._lock, self._open() as db:
            db.execute("BEGIN IMMEDIATE")
            for actor in (msg["sender"], msg["recipient"]):
                if actor in FABRIC_SYSTEM_ACTORS:
                    continue
                row = db.execute("SELECT id FROM fabric_operators WHERE id=?", (actor,)).fetchone()
                if row is None:
                    db.rollback()
                    return None
            out = self._append_fabric_message(db, msg["kind"], msg["sender"], msg["recipient"], msg["subject"], msg["body"])
            db.commit()
            return out

    def list_fabric_messages(self, kind=None, sender=None, recipient=None, limit=200) -> list[dict]:
        if type(limit) is not int or not 1 <= limit <= 200:
            limit = 200
        with self._open() as db:
            clauses = []
            params: list = []
            for column, value in (("kind", kind), ("sender", sender), ("recipient", recipient)):
                if value is not None:
                    clauses.append(f"{column}=?")
                    params.append(value)
            where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
            rows = db.execute(f"SELECT * FROM fabric_messages{where} ORDER BY seq DESC LIMIT ?", (*params, limit)).fetchall()
            return [self._message_dict(row) for row in rows]

    @staticmethod
    def _message_dict(row) -> dict:
        message = dict(row)
        message["body"] = json.loads(message["body"])
        return message

    def verify_fabric(self) -> dict:
        with self._lock, self._open() as db:
            rows = db.execute("SELECT seq,at,message_id,kind,sender,recipient,subject,body,status,prior_hash,event_hash FROM fabric_messages ORDER BY seq").fetchall()
            prev = "0" * 64
            for row in rows:
                entry = dict(row)
                event = {k: entry[k] for k in ("at", "message_id", "kind", "sender", "recipient", "subject", "body", "status", "prior_hash")}
                if entry["prior_hash"] != prev or digest(event) != entry["event_hash"]:
                    return {"integrity": "FAIL", "seq": entry["seq"]}
                prev = entry["event_hash"]
            return {"integrity": "PASS", "events": len(rows)}

    def create_handover(self, payload: object) -> dict | None:
        """Store a handover packet and write it to the Evidence Ledger.
        Returns None when the sender or recipient is not a registered operator
        (or the system actor 'nexus')."""
        handover = validate_handover(payload)
        handover_id = "handover-" + secrets.token_hex(6)
        now = iso_utc()
        with self._lock, self._open() as db:
            db.execute("BEGIN IMMEDIATE")
            for actor in (handover["sender"], handover["recipient"]):
                if actor in FABRIC_SYSTEM_ACTORS:
                    continue
                row = db.execute("SELECT id FROM fabric_operators WHERE id=?", (actor,)).fetchone()
                if row is None:
                    db.rollback()
                    return None
            db.execute("INSERT INTO fabric_handovers(handover_id,at,sender,recipient,context,summary,open_items,evidence_refs,status,body,updated) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                       (handover_id, now, handover["sender"], handover["recipient"], handover["context"], handover["summary"], stable_json(handover["open_items"]), stable_json(handover["evidence_refs"]), "open", stable_json(handover["body"]), now))
            self._append_fabric_message(db, "handover", handover["sender"], handover["recipient"],
                                        f"Handover {handover_id}", {"handover_id": handover_id, "context": handover["context"], "summary": handover["summary"]})
            db.commit()
        return self.get_handover(handover_id)

    def get_handover(self, handover_id: str) -> dict | None:
        with self._open() as db:
            row = db.execute("SELECT * FROM fabric_handovers WHERE handover_id=?", (handover_id,)).fetchone()
            return self._handover_dict(row) if row else None

    @staticmethod
    def _handover_dict(row) -> dict:
        handover = dict(row)
        handover["open_items"] = json.loads(handover["open_items"])
        handover["evidence_refs"] = json.loads(handover["evidence_refs"])
        handover["body"] = json.loads(handover["body"])
        return handover

    def list_handovers(self, status: str | None = None) -> list[dict]:
        with self._open() as db:
            if status is None:
                rows = db.execute("SELECT * FROM fabric_handovers ORDER BY at DESC").fetchall()
            else:
                rows = db.execute("SELECT * FROM fabric_handovers WHERE status=? ORDER BY at DESC", (status,)).fetchall()
            return [self._handover_dict(row) for row in rows]

    def create_review(self, payload: object) -> dict | None:
        """Store a review request and write it to the Evidence Ledger.
        Returns None when the requester or reviewer is not a registered operator
        (or the system actor 'nexus')."""
        review = validate_review(payload)
        review_id = "review-" + secrets.token_hex(6)
        now = iso_utc()
        with self._lock, self._open() as db:
            db.execute("BEGIN IMMEDIATE")
            for actor in (review["requester"], review["reviewer"]):
                if actor in FABRIC_SYSTEM_ACTORS:
                    continue
                row = db.execute("SELECT id FROM fabric_operators WHERE id=?", (actor,)).fetchone()
                if row is None:
                    db.rollback()
                    return None
            db.execute("INSERT INTO fabric_reviews(review_id,at,requester,reviewer,subject,detail,status,resolution,resolved_at) VALUES(?,?,?,?,?,?,'open',NULL,NULL)",
                       (review_id, now, review["requester"], review["reviewer"], review["subject"], review["detail"]))
            self._append_fabric_message(db, "review_request", review["requester"], review["reviewer"],
                                        f"Review requested {review_id}", {"review_id": review_id, "subject": review["subject"]})
            db.commit()
        return self.get_review(review_id)

    def resolve_review(self, review_id: str, resolution: str) -> dict | None:
        """Close an open review with a resolution and write it to the ledger.
        Returns None for an unknown review; raises GateError for a bad
        resolution or a review that is not open."""
        if not isinstance(resolution, str) or not 1 <= len(resolution) <= 4000:
            raise GateError("Invalid review resolution")
        now = iso_utc()
        with self._lock, self._open() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT * FROM fabric_reviews WHERE review_id=?", (review_id,)).fetchone()
            if row is None:
                db.rollback()
                return None
            if row["status"] != "open":
                db.rollback()
                raise GateError(f"Review not open, found {row['status']}")
            db.execute("UPDATE fabric_reviews SET status='closed',resolution=?,resolved_at=? WHERE review_id=?", (resolution, now, review_id))
            self._append_fabric_message(db, "review_request", row["reviewer"], row["requester"],
                                        f"Review resolved {review_id}", {"review_id": review_id, "resolution": resolution})
            db.commit()
        return self.get_review(review_id)

    def get_review(self, review_id: str) -> dict | None:
        with self._open() as db:
            row = db.execute("SELECT * FROM fabric_reviews WHERE review_id=?", (review_id,)).fetchone()
            return dict(row) if row else None

    def list_reviews(self, status: str | None = None) -> list[dict]:
        with self._open() as db:
            if status is None:
                rows = db.execute("SELECT * FROM fabric_reviews ORDER BY at DESC").fetchall()
            else:
                rows = db.execute("SELECT * FROM fabric_reviews WHERE status=? ORDER BY at DESC", (status,)).fetchall()
            return [dict(row) for row in rows]

    def fabric_ledger(self) -> dict:
        """Evidence Ledger summary: hash-chain verification plus counts."""
        with self._open() as db:
            operators = db.execute("SELECT COUNT(*) FROM fabric_operators").fetchone()[0]
            messages = db.execute("SELECT COUNT(*) FROM fabric_messages").fetchone()[0]
            handovers = db.execute("SELECT COUNT(*) FROM fabric_handovers").fetchone()[0]
            open_handovers = db.execute("SELECT COUNT(*) FROM fabric_handovers WHERE status='open'").fetchone()[0]
            reviews = db.execute("SELECT COUNT(*) FROM fabric_reviews").fetchone()[0]
            open_reviews = db.execute("SELECT COUNT(*) FROM fabric_reviews WHERE status='open'").fetchone()[0]
        return {"verification": self.verify_fabric(), "operators": operators, "messages": messages,
                "handovers": handovers, "open_handovers": open_handovers,
                "reviews": reviews, "open_reviews": open_reviews}


def dispatch_state(store: WorkspaceStore, runtime_db: Path | None = None) -> dict:
    """Computed dispatch posture; never stored. The runtime mirror sync is
    throttled (v1.2: at most once a minute); workers, jobs and integrity are
    always re-read fresh on every call."""
    blockers: list[str] = []
    integrity = store.verify()
    if integrity["integrity"] != "PASS":
        blockers.append("STORE_INTEGRITY_FAIL")
    if runtime_db is not None:
        store.sync_jobs_from_runtime_throttled(runtime_db)
    workers = store.eligible_workers()
    if not workers:
        blockers.append("NO_ELIGIBLE_WORKER")
    ready = store.ready_jobs()
    if not ready:
        blockers.append("NO_READY_JOB")
    return {
        "dispatchAuthorized": not blockers,
        "blockers": blockers,
        "policy": "ZERO_SPEND",
        "eligibleWorkers": len(workers),
        "readyJobs": len(ready),
        "store": integrity,
    }


@dataclass(frozen=True)
class ServiceContext:
    root: Path
    token: str
    store: WorkspaceStore
    repo: Path | None = None
    repo_alias: str = "owner-controlled repo"
    foundry_archive: Path | None = None
    foundry_db: Path | None = None
    runtime_db: Path | None = None
    runtime_alias: str = "owner-runtime"
    logical_db: Path | None = None
    logical_service_root: Path | None = None


class Handler(BaseHTTPRequestHandler):
    server_version = "KernelNexusLocal/4"
    ctx: ServiceContext

    def log_message(self, format: str, *args: object) -> None:
        # Avoid logging Authorization or request bodies; only endpoint + response.
        if args and "Authorization" not in format:
            print("[nexus-local] " + format % args, flush=True)

    def headers_common(self, status: int, content_type: str, n: int):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(n))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Cross-Origin-Opener-Policy", "same-origin")
        self.send_header("X-Frame-Options", "DENY")
        self.end_headers()

    def json_response(self, code: int, payload: object):
        data = stable_json(payload).encode("utf-8")
        self.headers_common(code, "application/json; charset=utf-8", len(data))
        self.wfile.write(data)

    def authenticated(self) -> bool:
        auth = self.headers.get("Authorization", "")
        return hmac.compare_digest(auth, "Bearer " + self.ctx.token)

    def same_origin(self) -> bool:
        origin = self.headers.get("Origin", "")
        if not origin:
            return True  # Authenticated CLI (no browser Origin) is permitted.
        # A browser must make authenticated requests from the same local origin.
        try:
            u = urlparse(origin)
            return (u.scheme == "http" and u.hostname in {"127.0.0.1", "localhost"}
                    and u.port == self.server.server_port and not u.username
                    and not u.password and not u.path.strip("/") and not u.query)
        except ValueError:
            return False

    def secure(self) -> bool:
        if not self.authenticated():
            self.json_response(HTTPStatus.UNAUTHORIZED, {"error": "Authentication required"})
            return False
        if not self.same_origin():
            self.json_response(HTTPStatus.FORBIDDEN, {"error": "Origin mismatch"})
            return False
        return True

    def do_GET(self):
        path = urlparse(self.path).path
        if path.startswith("/api/"):
            if not self.secure():
                return
            try:
                if path == "/api/v1/health":
                    state = dispatch_state(self.ctx.store, self.ctx.runtime_db)
                    healthy = state["store"]["integrity"] == "PASS"
                    self.json_response(200 if healthy else 503, {
                        "status": "local-ready" if healthy else "local-degraded",
                        "policy": "ZERO_SPEND", "dispatchAuthorized": state["dispatchAuthorized"],
                        "dispatch": state,
                        "store": state["store"],
                        "fabric": self.ctx.store.fabric_ledger(),
                    })
                elif path == "/api/v1/ping":
                    # v1.2 cheap liveness probe: auth gate only, no store or
                    # runtime access, so it answers even when the box is
                    # starved or the store lock is busy.
                    self.json_response(200, {
                        "status": "ok", "service": "kernel-nexus-local",
                        "version": "1.2",
                        "uptime_s": round(time.monotonic() - _STARTED_MONOTONIC, 1),
                    })
                elif path == "/api/v1/source-head":
                    if self.ctx.repo is None:
                        self.json_response(503, {"error": "Local repository collector not configured", "dispatchAuthorized": False})
                    else:
                        try:
                            self.json_response(200, read_local_head(self.ctx.repo, self.ctx.repo_alias))
                        except (SourceUnavailable, ValueError):
                            self.json_response(503, {"error": "Configured local Git source is unavailable", "dispatchAuthorized": False})
                elif path == "/api/v1/unification":
                    if self.ctx.repo is None:
                        self.json_response(503, {"error": "Explicit local repository not configured", "dispatchAuthorized": False})
                    else:
                        try:
                            self.json_response(200, build_projection(self.ctx.repo, self.ctx.foundry_archive, self.ctx.foundry_db))
                        except (ProjectionError, OSError, sqlite3.Error):
                            self.json_response(503, {"error": "Local source projection unavailable or invalid", "dispatchAuthorized": False})
                elif path == "/api/v1/runtime-observation":
                    if self.ctx.runtime_db is None:
                        self.json_response(503, {"error": "Explicit canonical runtime database not configured", "dispatchAuthorized": False})
                    else:
                        try:
                            self.json_response(200, project_runtime(self.ctx.runtime_db, self.ctx.runtime_alias))
                        except RuntimeProjectionError:
                            self.json_response(503, {"error": "Canonical runtime evidence unavailable or invalid", "dispatchAuthorized": False})
                elif path == "/api/v1/logical-fleet-observation":
                    if self.ctx.logical_db is None:
                        self.json_response(503, {"error": "Explicit owner logical-fleet database not configured", "dispatchAuthorized": False})
                    else:
                        try:
                            self.json_response(200, project_logical_fleet(
                                self.ctx.logical_db, "owner-logical-fleet", self.ctx.logical_service_root,
                            ))
                        except RuntimeProjectionError:
                            self.json_response(503, {"error": "Logical-fleet evidence unavailable or invalid", "dispatchAuthorized": False})
                elif path == "/api/v1/workers":
                    self.json_response(200, {"workers": self.ctx.store.list_workers()})
                elif path == "/api/v1/jobs":
                    self.ctx.store.sync_jobs_from_runtime(self.ctx.runtime_db)
                    self.json_response(200, {"jobs": self.ctx.store.list_jobs()})
                elif path == "/api/v1/jobs/next":
                    worker_id = parse_qs(urlparse(self.path).query).get("worker_id", [None])[0]
                    if not worker_id:
                        self.json_response(422, {"error": "worker_id required"})
                    else:
                        self.ctx.store.sync_jobs_from_runtime(self.ctx.runtime_db)
                        job = self.ctx.store.claim_next(worker_id)
                        self.json_response(200, {"job": job, "status": "claimed" if job else "idle"})
                elif path == "/api/v1/fabric/operators":
                    self.json_response(200, {"operators": self.ctx.store.operator_presence()})
                elif path.startswith("/api/v1/fabric/operators/"):
                    operator_id = path[len("/api/v1/fabric/operators/"):]
                    if not operator_id or "/" in operator_id:
                        self.json_response(404, {"error": "Unknown endpoint"})
                    else:
                        operator = self.ctx.store.get_operator(operator_id)
                        if operator is None:
                            self.json_response(404, {"error": "Unknown operator"})
                        else:
                            self.json_response(200, {"operator": operator})
                elif path == "/api/v1/fabric/messages":
                    query = parse_qs(urlparse(self.path).query)
                    limit_raw = query.get("limit", [None])[0]
                    try:
                        limit = int(limit_raw) if limit_raw is not None else 200
                    except ValueError:
                        limit = 200
                    self.json_response(200, {"messages": self.ctx.store.list_fabric_messages(
                        kind=query.get("kind", [None])[0],
                        sender=query.get("sender", [None])[0],
                        recipient=query.get("recipient", [None])[0],
                        limit=limit)})
                elif path == "/api/v1/fabric/handovers":
                    query = parse_qs(urlparse(self.path).query)
                    self.json_response(200, {"handovers": self.ctx.store.list_handovers(query.get("status", [None])[0])})
                elif path.startswith("/api/v1/fabric/handovers/"):
                    handover_id = path[len("/api/v1/fabric/handovers/"):]
                    if not handover_id or "/" in handover_id:
                        self.json_response(404, {"error": "Unknown endpoint"})
                    else:
                        handover = self.ctx.store.get_handover(handover_id)
                        if handover is None:
                            self.json_response(404, {"error": "Unknown handover"})
                        else:
                            self.json_response(200, {"handover": handover})
                elif path == "/api/v1/fabric/reviews":
                    query = parse_qs(urlparse(self.path).query)
                    self.json_response(200, {"reviews": self.ctx.store.list_reviews(query.get("status", [None])[0])})
                elif path.startswith("/api/v1/fabric/reviews/"):
                    review_id = path[len("/api/v1/fabric/reviews/"):]
                    if not review_id or "/" in review_id:
                        self.json_response(404, {"error": "Unknown endpoint"})
                    else:
                        review = self.ctx.store.get_review(review_id)
                        if review is None:
                            self.json_response(404, {"error": "Unknown review"})
                        else:
                            self.json_response(200, {"review": review})
                elif path == "/api/v1/fabric/ledger":
                    self.json_response(200, self.ctx.store.fabric_ledger())
                elif path == "/api/v1/workspace":
                    self.json_response(200, self.ctx.store.read() or {"workspace": None, "revision": 0})
                elif path == "/api/v1/events":
                    self.json_response(200, {"events": self.ctx.store.events(), "verification": self.ctx.store.verify()})
                else:
                    self.json_response(404, {"error": "Unknown endpoint"})
            except GateError as e:
                self.json_response(409, {"error": str(e)})
            return
        if path not in ALLOWED_ASSETS:
            self.json_response(404, {"error": "Unknown asset"})
            return
        file = self.ctx.root / ("index.html" if path == "/" else path.lstrip("/"))
        try:
            data = file.read_bytes()
        except OSError:
            self.json_response(404, {"error": "Asset missing"})
            return
        self.headers_common(200, TYPES.get(file.suffix, "application/octet-stream"), len(data))
        self.wfile.write(data)

    def do_PUT(self):
        if not self.secure():
            return
        if urlparse(self.path).path != "/api/v1/workspace":
            self.json_response(404, {"error": "Unknown endpoint"})
            return
        try:
            n = int(self.headers.get("Content-Length", "-1"))
        except ValueError:
            n = -1
        if not 0 <= n <= MAX_BODY:
            self.json_response(413, {"error": "Payload size rejected"})
            return
        try:
            expected = int(self.headers.get("If-Match", "-1"))
            body = json.loads(self.rfile.read(n))
            if self.ctx.store.verify()["integrity"] != "PASS":
                self.json_response(409, {"error": "Audit integrity failed; operator workspace is read-only"})
                return
            result = self.ctx.store.put(body, expected)
            self.json_response(200, {"stored": True, **result, "dispatchAuthorized": False})
        except (ValueError, GateError) as e:
            status = 409 if "REVISION_CONFLICT" in str(e) else 422
            self.json_response(status, {"error": str(e)})
        except (OSError, sqlite3.Error) as e:
            self.json_response(500, {"error": "Local persistence failed; inspect server logs"})


    def read_json_body(self):
        try:
            n = int(self.headers.get("Content-Length", "-1"))
        except ValueError:
            n = -1
        if not 0 <= n <= MAX_BODY:
            self.json_response(413, {"error": "Payload size rejected"})
            return None
        if n == 0:
            return {}
        try:
            return json.loads(self.rfile.read(n))
        except ValueError:
            self.json_response(422, {"error": "Invalid JSON payload"})
            return None

    def do_POST(self):
        if not self.secure():
            return
        path = urlparse(self.path).path
        if path == "/api/v1/workers/register":
            body = self.read_json_body()
            if body is None:
                return
            try:
                worker = self.ctx.store.register_worker(body)
            except (ValueError, GateError) as e:
                self.json_response(422, {"error": str(e)})
                return
            except sqlite3.Error:
                self.json_response(500, {"error": "Local persistence failed; inspect server logs"})
                return
            self.json_response(200, {"registered": True, "worker": worker})
            return
        if path == "/api/v1/workers/heartbeat":
            body = self.read_json_body()
            if body is None:
                return
            worker_id = body.get("id") if isinstance(body, dict) else None
            if not isinstance(worker_id, str) or not worker_id:
                self.json_response(422, {"error": "Worker id required"})
                return
            try:
                worker = self.ctx.store.heartbeat_worker(
                    worker_id, body.get("available_memory_mb"),
                    body.get("status"), body.get("pid"))
            except (ValueError, GateError) as e:
                self.json_response(422, {"error": str(e)})
                return
            except sqlite3.Error:
                self.json_response(500, {"error": "Local persistence failed; inspect server logs"})
                return
            if worker is None:
                self.json_response(404, {"error": "Unknown worker; register first"})
                return
            self.json_response(200, {"heartbeat": True, "worker": worker})
            return
        if path.startswith("/api/v1/jobs/") and path.endswith("/dispatch"):
            job_id = path[len("/api/v1/jobs/"):-len("/dispatch")]
            if not job_id or "/" in job_id:
                self.json_response(404, {"error": "Unknown endpoint"})
                return
            body = self.read_json_body()
            if body is None:
                return
            worker_id = body.get("worker_id") if isinstance(body, dict) else None
            try:
                self.ctx.store.sync_jobs_from_runtime(self.ctx.runtime_db)
                job = self.ctx.store.dispatch_job(job_id, worker_id)
            except (ValueError, GateError) as e:
                self.json_response(409, {"error": str(e)})
                return
            except sqlite3.Error:
                self.json_response(500, {"error": "Local persistence failed; inspect server logs"})
                return
            self.json_response(200, {"dispatched": True, "job": job})
            return
        if path.startswith("/api/v1/jobs/") and path.endswith("/requeue"):
            job_id = path[len("/api/v1/jobs/"):-len("/requeue")]
            if not job_id or "/" in job_id:
                self.json_response(404, {"error": "Unknown endpoint"})
                return
            body = self.read_json_body()
            if body is None:
                return
            try:
                self.ctx.store.sync_jobs_from_runtime(self.ctx.runtime_db)
                job = self.ctx.store.requeue_job(job_id)
            except (ValueError, GateError) as e:
                self.json_response(409, {"error": str(e)})
                return
            except sqlite3.Error:
                self.json_response(500, {"error": "Local persistence failed; inspect server logs"})
                return
            if job is None:
                self.json_response(404, {"error": "Unknown job"})
                return
            self.json_response(200, {"requeued": True, "job": job})
            return
        if path.startswith("/api/v1/jobs/") and path.endswith("/receipt"):
            job_id = path[len("/api/v1/jobs/"):-len("/receipt")]
            if not job_id or "/" in job_id:
                self.json_response(404, {"error": "Unknown endpoint"})
                return
            body = self.read_json_body()
            if body is None:
                return
            if not isinstance(body, dict):
                self.json_response(422, {"error": "Receipt payload must be an object"})
                return
            try:
                job = self.ctx.store.receipt_job(job_id, body.get("result_sha"), body.get("status"), body.get("evidence"), body.get("owner"))
            except (ValueError, GateError) as e:
                self.json_response(409, {"error": str(e)})
                return
            except sqlite3.Error:
                self.json_response(500, {"error": "Local persistence failed; inspect server logs"})
                return
            self.json_response(200, {"receipt": True, "job": job})
            return
        if path == "/api/v1/fabric/operators/register":
            body = self.read_json_body()
            if body is None:
                return
            try:
                operator = self.ctx.store.register_operator(body)
            except (ValueError, GateError) as e:
                self.json_response(422, {"error": str(e)})
                return
            except sqlite3.Error:
                self.json_response(500, {"error": "Local persistence failed; inspect server logs"})
                return
            self.json_response(200, {"registered": True, "operator": operator})
            return
        if path == "/api/v1/fabric/operators/heartbeat":
            body = self.read_json_body()
            if body is None:
                return
            operator_id = body.get("id") if isinstance(body, dict) else None
            if not isinstance(operator_id, str) or not operator_id:
                self.json_response(422, {"error": "Operator id required"})
                return
            try:
                operator = self.ctx.store.operator_heartbeat(
                    operator_id, body.get("status"), body.get("capabilities"))
            except (ValueError, GateError) as e:
                self.json_response(422, {"error": str(e)})
                return
            except sqlite3.Error:
                self.json_response(500, {"error": "Local persistence failed; inspect server logs"})
                return
            if operator is None:
                self.json_response(404, {"error": "Unknown operator; register first"})
                return
            self.json_response(200, {"heartbeat": True, "operator": operator})
            return
        if path == "/api/v1/fabric/messages":
            body = self.read_json_body()
            if body is None:
                return
            try:
                message = self.ctx.store.send_fabric_message(body)
            except (ValueError, GateError) as e:
                self.json_response(422, {"error": str(e)})
                return
            except sqlite3.Error:
                self.json_response(500, {"error": "Local persistence failed; inspect server logs"})
                return
            if message is None:
                self.json_response(404, {"error": "Unknown fabric actor; register first"})
                return
            self.json_response(200, {"sent": True, "message": message})
            return
        if path == "/api/v1/fabric/handovers":
            body = self.read_json_body()
            if body is None:
                return
            try:
                handover = self.ctx.store.create_handover(body)
            except (ValueError, GateError) as e:
                self.json_response(422, {"error": str(e)})
                return
            except sqlite3.Error:
                self.json_response(500, {"error": "Local persistence failed; inspect server logs"})
                return
            if handover is None:
                self.json_response(404, {"error": "Unknown fabric actor; register first"})
                return
            self.json_response(200, {"handover": handover})
            return
        if path == "/api/v1/fabric/reviews":
            body = self.read_json_body()
            if body is None:
                return
            try:
                review = self.ctx.store.create_review(body)
            except (ValueError, GateError) as e:
                self.json_response(422, {"error": str(e)})
                return
            except sqlite3.Error:
                self.json_response(500, {"error": "Local persistence failed; inspect server logs"})
                return
            if review is None:
                self.json_response(404, {"error": "Unknown fabric actor; register first"})
                return
            self.json_response(200, {"review": review})
            return
        if path.startswith("/api/v1/fabric/reviews/") and path.endswith("/resolve"):
            review_id = path[len("/api/v1/fabric/reviews/"):-len("/resolve")]
            if not review_id or "/" in review_id:
                self.json_response(404, {"error": "Unknown endpoint"})
                return
            body = self.read_json_body()
            if body is None:
                return
            if not isinstance(body, dict):
                self.json_response(422, {"error": "Resolution payload must be an object"})
                return
            try:
                review = self.ctx.store.resolve_review(review_id, body.get("resolution"))
            except GateError as e:
                self.json_response(409 if "not open" in str(e) else 422, {"error": str(e)})
                return
            except ValueError as e:
                self.json_response(422, {"error": str(e)})
                return
            except sqlite3.Error:
                self.json_response(500, {"error": "Local persistence failed; inspect server logs"})
                return
            if review is None:
                self.json_response(404, {"error": "Unknown review"})
                return
            self.json_response(200, {"resolved": True, "review": review})
            return
        self.json_response(404, {"error": "Unknown endpoint"})


def serve(root: Path, db: Path, port: int, token: str, repo: Path | None = None, repo_alias: str = "owner-controlled repo", foundry_archive: Path | None = None, foundry_db: Path | None = None, runtime_db: Path | None = None, runtime_alias: str = "owner-runtime", logical_db: Path | None = None, logical_service_root: Path | None = None):
    if not (32 <= len(token) <= 256):
        raise GateError("Local token must be 32-256 characters and provided securely")
    root = root.resolve()
    ctx = ServiceContext(root, token, WorkspaceStore(db), repo, repo_alias, foundry_archive, foundry_db, runtime_db, runtime_alias, logical_db, logical_service_root)
    class Bound(Handler):
        pass
    Bound.ctx = ctx
    httpd = ThreadingHTTPServer(("127.0.0.1", port), Bound)
    print(f"KERNEL+ Nexus v4 local gateway at http://127.0.0.1:{httpd.server_port} (ZERO_SPEND; no remote dispatch)", flush=True)
    try:
        httpd.serve_forever(poll_interval=0.5)
    finally:
        httpd.server_close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("serve", nargs="?", default="serve")
    parser.add_argument("--port", type=int, default=8768)
    parser.add_argument("--db", type=Path, default=Path("./.local/nexus.sqlite3"))
    parser.add_argument("--root", type=Path, default=HERE)
    parser.add_argument("--repo-path", type=Path, default=None, help="Explicit owned local repository; never scanned or fetched")
    parser.add_argument("--repo-alias", type=str, default="owner-controlled repo")
    parser.add_argument("--foundry-archive", type=Path, default=None, help="Optional explicit local v2.4 ZIP; metadata only")
    parser.add_argument("--foundry-db", type=Path, default=None, help="Optional explicit local Foundry SQLite database; aggregates only")
    parser.add_argument("--runtime-db", type=Path, default=None, help="Explicit canonical KERNEL runtime SQLite file; read-only observation")
    parser.add_argument("--runtime-alias", default="owner-runtime", help="Short non-secret device label")
    parser.add_argument("--logical-db", type=Path, default=None, help="Explicit KERNEL logical-fleet backlog SQLite; read-only")
    parser.add_argument("--logical-service-root", type=Path, default=None, help="Optional owner runit directory for disabled-service observations only")
    args = parser.parse_args()
    token = os.environ.get("KERNEL_NEXUS_TOKEN", "")
    serve(args.root, args.db, args.port, token, args.repo_path, args.repo_alias, args.foundry_archive, args.foundry_db, args.runtime_db, args.runtime_alias, args.logical_db, args.logical_service_root)

if __name__ == "__main__":
    main()