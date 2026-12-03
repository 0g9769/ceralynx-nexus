#!/usr/bin/env python3
"""KERNEL+ Nexus v1 — read-only operator dashboard (stdlib only).

Polls the local gateway (127.0.0.1:8768) with the operator token from the
KERNEL_NEXUS_TOKEN environment variable and serves a status page on
127.0.0.1:8769. The token stays in this process and is never sent to the
browser, logged, or written anywhere.

Read-only by design: no dispatch, claim, receipt, register, or requeue
actions are exposed here. Those stay operator-only via the gateway API.

Usage:
    python operator-dashboard.py            # serve on 127.0.0.1:8769
    python operator-dashboard.py --once     # print a console status table and exit
    python operator-dashboard.py --port 8790
    python operator-dashboard.py --gateway-port 18768 --once   # gateway on a non-default port
"""
from __future__ import annotations

import argparse
import html
import json
import os
import sys
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

GATEWAY = "http://127.0.0.1:8768"


def token() -> str:
    value = os.environ.get("KERNEL_NEXUS_TOKEN", "")
    if len(value) < 32:
        print(
            "operator-dashboard: KERNEL_NEXUS_TOKEN is not set (or too short).\n"
            "Set it in this shell first, e.g.:\n"
            '  setx KERNEL_NEXUS_TOKEN "<token generated locally>"\n'
            "then open a new terminal. The token is never printed or stored by this script.",
            file=sys.stderr,
        )
        raise SystemExit(2)
    return value


def gateway_get(path: str) -> dict:
    req = urllib.request.Request(
        GATEWAY + path,
        headers={"Authorization": "Bearer " + token()},
        method="GET",
    )
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        try:
            return {"_error": f"HTTP {e.code}", **json.loads(e.read().decode("utf-8"))}
        except Exception:
            return {"_error": f"HTTP {e.code}"}
    except Exception as e:  # gateway down, refused, timeout: fail-closed, report it
        return {"_error": f"gateway unreachable: {e}"}


def snapshot() -> dict:
    return {
        "health": gateway_get("/api/v1/health"),
        "workers": gateway_get("/api/v1/workers"),
        "jobs": gateway_get("/api/v1/jobs"),
    }


def _cell(value) -> str:
    if isinstance(value, (list, dict)):
        value = json.dumps(value, sort_keys=True)
    return html.escape("" if value is None else str(value))


def _table(rows, columns):
    head = "".join(f"<th>{html.escape(c)}</th>" for c in columns)
    body = ""
    for row in rows:
        body += "<tr>" + "".join(f"<td>{_cell(row.get(c))}</td>" for c in columns) + "</tr>\n"
    return f"<table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table>"


def render_page(snap: dict) -> str:
    health = snap["health"]
    dispatch = health.get("dispatch", {}) if isinstance(health, dict) else {}
    workers = snap["workers"].get("workers", []) if isinstance(snap["workers"], dict) else []
    jobs = snap["jobs"].get("jobs", []) if isinstance(snap["jobs"], dict) else []
    err = health.get("_error", "") if isinstance(health, dict) else "bad health payload"
    authorised = dispatch.get("dispatchAuthorized")
    badge = (
        "AUTHORISED" if authorised is True
        else "NOT AUTHORISED" if authorised is False
        else "UNKNOWN"
    )
    blockers = (
        ", ".join(dispatch.get("blockers") or ["none"])
        if isinstance(dispatch, dict) and not err else "?"
    )
    worker_cols = ["id", "lane", "host", "pid", "status", "available_memory_mb", "last_seen"]
    job_cols = ["job_id", "status", "priority", "owner", "result_sha"]
    return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><title>Nexus v1 — operator status</title>
<style>body{{font-family:system-ui,sans-serif;margin:2rem;max-width:960px}}
table{{border-collapse:collapse;margin:1rem 0}}th,td{{border:1px solid #999;padding:.3rem .6rem;text-align:left}}
.badge{{font-weight:700;padding:.2rem .6rem;border:1px solid #333}}</style></head>
<body>
<h1>KERNEL+ Nexus v1 — operator status</h1>
<p>Gateway: {html.escape(GATEWAY)} (loopback only) &middot; Policy: ZERO_SPEND</p>
<p><span class="badge">Dispatch: {html.escape(badge)}</span></p>
<p>Status: {html.escape(str(health.get("status", err)))} &middot;
Blockers: {html.escape(blockers)} &middot;
Eligible workers: {html.escape(str(dispatch.get("eligibleWorkers", "?")))} &middot;
Ready jobs: {html.escape(str(dispatch.get("readyJobs", "?")))} &middot;
Store: {html.escape(str((dispatch.get("store") or {{}}).get("integrity", "?")))}</p>
<p><em>Read-only dashboard. Dispatch, claim, receipt and requeue stay
operator-only via the gateway API. Refresh the page to re-poll.</em></p>
<h2>Workers ({len(workers)})</h2>
{_table(workers, worker_cols) if workers else "<p>None registered.</p>"}
<h2>Jobs ({len(jobs)})</h2>
{_table(jobs, job_cols) if jobs else "<p>None.</p>"}
</body></html>"""


def console_report(snap: dict) -> str:
    health = snap["health"]
    dispatch = health.get("dispatch", {}) if isinstance(health, dict) else {}
    workers = snap["workers"].get("workers", []) if isinstance(snap["workers"], dict) else []
    jobs = snap["jobs"].get("jobs", []) if isinstance(snap["jobs"], dict) else []
    if isinstance(health, dict) and health.get("_error"):
        blocker_text = "?"
    else:
        blocker_text = ", ".join(dispatch.get("blockers") or ["none"])
    lines = [
        "Nexus v1 status",
        f"  health: {health.get('status', health.get('_error', '?'))}",
        f"  dispatchAuthorized: {dispatch.get('dispatchAuthorized', '?')}",
        f"  blockers: {blocker_text}",
        f"  eligibleWorkers: {dispatch.get('eligibleWorkers', '?')}  readyJobs: {dispatch.get('readyJobs', '?')}",
        f"  store: {(dispatch.get('store') or {}).get('integrity', '?')}",
        f"  workers ({len(workers)}):",
    ]
    for w in workers:
        lines.append(
            f"    {w.get('id')} lane={w.get('lane')} host={w.get('host')} "
            f"mem={w.get('available_memory_mb')}MB last_seen={w.get('last_seen')} status={w.get('status')}"
        )
    lines.append(f"  jobs ({len(jobs)}):")
    for j in jobs:
        lines.append(
            f"    {j.get('job_id')} status={j.get('status')} priority={j.get('priority')} "
            f"owner={j.get('owner') or '-'}"
        )
    return "\n".join(lines)


class DashboardHandler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        if self.path not in ("/", "/index.html"):
            self.send_response(404)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        page = render_page(snapshot()).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(page)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(page)


def main():
    global GATEWAY
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8769)
    parser.add_argument("--gateway-port", type=int, default=8768,
                        help="port the gateway listens on (default 8768)")
    parser.add_argument("--once", action="store_true", help="print status and exit")
    args = parser.parse_args()
    GATEWAY = f"http://127.0.0.1:{args.gateway_port}"
    token()  # fail fast if the operator token is missing
    if args.once:
        print(console_report(snapshot()))
        return
    server = ThreadingHTTPServer(("127.0.0.1", args.port), DashboardHandler)
    print(f"operator dashboard on http://127.0.0.1:{args.port} (read-only, loopback only)", flush=True)
    try:
        server.serve_forever(poll_interval=0.5)
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
