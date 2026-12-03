"""Fail-closed, source-labelled observation of KERNEL's separate logical-fleet backlog.

KERNEL logical-fleet task states are NOT Nexus MCP jobs or verified device effects.
This adapter reads only an explicitly supplied SQLite database and optional
owner-supplied runit directory; it never starts a service or advances a queue.
"""
from __future__ import annotations

from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
import os
import sqlite3

from nexus_runtime_projection import RuntimeProjectionError, _nonsecret, heartbeat_age as _heartbeat_age

MAX_TASKS = 2_000_000
MAX_WORKERS = 100
LANE_SERVICES = {
    "general": "kernel-logical-worker-general",
    "verify": "kernel-logical-worker-verify",
    "workspace": "kernel-logical-worker-ws",
    "pr": "kernel-logical-worker-pr",
}


def _service_disabled(lane: str, root: Path | None) -> bool | None:
    if root is None or lane not in LANE_SERVICES:
        return None
    if not root.is_dir():
        return None
    service = root / LANE_SERVICES[lane]
    if not service.is_dir():
        return None
    return (service / "down").is_file()


def _current_worker_process(worker_id: str, pid: object) -> bool | None:
    # PID alone is never identity proof. Require the expected worker ID in the
    # running Python command line. Fail safely on procfs denial and PID reuse.
    if not isinstance(pid, int) or pid <= 1:
        return False
    cmdline_path = Path("/proc") / str(pid) / "cmdline"
    if not cmdline_path.is_file():
        return None
    try:
        arguments = cmdline_path.read_bytes().split(b"\0")
        args = [value.decode("utf-8", "replace") for value in arguments if value]
        for i in range(len(args) - 1):
            if args[i] == "--worker-id" and args[i + 1] == worker_id:
                return any("kernel_autonomy_backlog.py" in x for x in args)
        return False
    except (OSError, PermissionError):
        return None


def project_logical_fleet(
    db_path: Path, source_alias: str = "pixel-logical-fleet",
    service_root: Path | None = None, max_fresh_seconds: int = 180,
) -> dict:
    if type(max_fresh_seconds) is not int or not 30 <= max_fresh_seconds <= 3600:
        raise RuntimeProjectionError("Heartbeat freshness policy outside allowed range")
    alias = _nonsecret(source_alias, 80)
    path = Path(db_path).expanduser()
    try:
        if path.is_symlink() or not path.is_file():
            raise RuntimeProjectionError("Logical-fleet database must be regular owner file")
        if not 0 < path.stat().st_size <= 2_000_000_000:
            raise RuntimeProjectionError("Logical-fleet database exceeds safety bound")
        with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True, timeout=3)) as db:
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA query_only=ON")
            db.execute("BEGIN")
            tables = {r[0] for r in db.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            )}
            if not {"tasks", "workers"}.issubset(tables):
                raise RuntimeProjectionError("Logical-fleet source schema missing")
            required = {
                "tasks": {"task_id", "kind", "lane", "state", "finished_at"},
                "workers": {"worker_id", "lane", "pid", "status", "last_seen"},
            }
            for table, needed in required.items():
                names = {r[1] for r in db.execute("PRAGMA table_info(" + table + ")")}
                if not needed.issubset(names):
                    raise RuntimeProjectionError("Logical-fleet schema incompatible")
            if db.execute("PRAGMA quick_check").fetchone()[0] != "ok":
                raise RuntimeProjectionError("Logical-fleet SQLite quick check failed")
            total = db.execute("SELECT COUNT(*) FROM tasks").fetchone()[0]
            workers_total = db.execute("SELECT COUNT(*) FROM workers").fetchone()[0]
            if total > MAX_TASKS or workers_total > MAX_WORKERS:
                raise RuntimeProjectionError("Logical-fleet source over safety cap")
            states = {
                _nonsecret(status, 60): count
                for status, count in db.execute("SELECT state,COUNT(*) FROM tasks GROUP BY state")
            }
            lane_rows = db.execute(
                "SELECT lane,state,COUNT(*) AS n FROM tasks GROUP BY lane,state ORDER BY lane,state LIMIT 100"
            )
            lanes = [
                {"lane": _nonsecret(r["lane"], 60),
                 "reportedState": _nonsecret(r["state"], 60), "count": r["n"]}
                for r in lane_rows
            ]
            last_finished = db.execute("SELECT MAX(finished_at) FROM tasks").fetchone()[0]
            now = datetime.now(timezone.utc)
            workers = []
            for row in db.execute(
                "SELECT worker_id,lane,pid,status,last_seen FROM workers ORDER BY lane,worker_id LIMIT ?",
                (MAX_WORKERS,)
            ):
                worker_id = _nonsecret(row["worker_id"])
                lane = _nonsecret(row["lane"], 60)
                age = _heartbeat_age(row["last_seen"], now)
                pid_matches = _current_worker_process(worker_id, row["pid"])
                disable = _service_disabled(lane, service_root)
                # A matching local process is still NOT a device-bound signature.
                fresh = age is not None and -30 <= age <= max_fresh_seconds
                workers.append({
                    "workerId": worker_id,
                    "lane": lane,
                    "reportedStatus": _nonsecret(row["status"], 60),
                    "lastSeen": str(row["last_seen"] or ""),
                    "heartbeatAgeSeconds": age,
                    "heartbeatRecent": bool(fresh),
                    "localProcessMatchesWorkerArgs": pid_matches,
                    "serviceDisabledByOwnerSentinel": disable,
                    "deviceIdentityAttested": False,
                    "independentHeartbeatVerification": False,
                })
            if sum(states.values()) != total:
                raise RuntimeProjectionError("Logical-fleet task count inconsistent")
    except sqlite3.Error as exc:
        raise RuntimeProjectionError("Read-only logical-fleet query failed") from exc
    return {
        "schema": "kernel.nexus.logical-fleet-observation/v1",
        "policy": "ZERO_SPEND",
        "collectedAt": now.isoformat(),
        "sourceAlias": alias,
        "sourceAuthority": "explicit-local-logical-fleet-sqlite",
        "readOnly": True,
        "dispatchAuthorized": False,
        "nexusRegistryLinked": False,
        "sourceChainVerified": False,
        "independentlyVerified": False,
        "taskCounts": {"total": total, "reportedStates": states,
                       "lastRecordedCompletion": last_finished},
        "laneCounts": lanes,
        "workerCounts": {
            "registered": workers_total,
            "recentHeartbeats": sum(bool(w["heartbeatRecent"]) for w in workers),
            "staleOrInvalidHeartbeats": sum(not w["heartbeatRecent"] for w in workers),
            "ownerDisabledServices": sum(w["serviceDisabledByOwnerSentinel"] is True for w in workers),
            "identityAttested": 0,
        },
        "workers": workers,
        "sourceIntegrity": "SQLITE_QUICK_CHECK_PASS_ONLY",
        "warnings": [
            "Task DONE/FAILED states are source-reported, not independently verified device effects.",
            "An IDLE row can be stale; inspect heartbeat age and owner-controlled service disabled flag.",
            "Live process-argument matching is not cryptographic identity or root-of-trust proof.",
            "This logical-fleet ledger is separate from AutoCERALYNX intake and the Nexus MCP registry.",
        ],
    }
