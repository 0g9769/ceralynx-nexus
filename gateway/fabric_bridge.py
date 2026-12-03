"""KERNEL+ Operator Fabric bridge — local Nexus SDK/CLI v0.1.

One command surface for the Fabric operators (ChatGPT, Brogan, AutoCERALYNX,
local models). Talks to the local Nexus gateway on loopback only, with the
operator bearer token from KERNEL_NEXUS_TOKEN. The token is never printed.
Read job state, receipts and health; scoped dispatch only through the
gateway's existing operator-authenticated routes. ZERO_SPEND: no network
beyond 127.0.0.1, no spend, no remote calls.

Usage: set KERNEL_NEXUS_TOKEN, then e.g.
    python fabric_bridge.py health
    python fabric_bridge.py operators
    python fabric_bridge.py operator-register --file fabric/capabilities.json
    python fabric_bridge.py message-send --kind note --sender brogan-01 --recipient nexus --subject hello --body-file body.json
    python fabric_bridge.py dispatch --job g3-workflow-packs
Set KERNEL_NEXUS_URL to point at a different loopback gateway (default
http://127.0.0.1:8768).
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.error
import urllib.request

BASE = os.environ.get("KERNEL_NEXUS_URL", "http://127.0.0.1:8768")


def token() -> str:
    tok = os.environ.get("KERNEL_NEXUS_TOKEN", "")
    if not (32 <= len(tok) <= 256):
        raise SystemExit("KERNEL_NEXUS_TOKEN is missing or out of range (32-256 chars)")
    return tok


def call(method, path, body=None):
    data = json.dumps(body).encode("utf-8") if body is not None else None
    req = urllib.request.Request(BASE + path, data=data, method=method)
    req.add_header("Authorization", "Bearer " + token())
    req.add_header("Accept", "application/json")
    if data is not None:
        req.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(req, timeout=15) as res:
            return res.status, json.loads(res.read() or b"{}")
    except urllib.error.HTTPError as e:
        try:
            payload = json.loads(e.read() or b"{}")
        except ValueError:
            payload = {"error": "unparseable error body"}
        return e.code, payload
    except OSError as e:
        return 0, {"error": f"gateway unreachable: {e}"}


def show(status, payload):
    print(json.dumps({"status": status, "result": payload}, indent=2, sort_keys=True))
    return 0 if 200 <= status < 300 else 1


def load_json_file(path):
    # utf-8-sig tolerates the BOM PowerShell 5.1 Out-File -Encoding utf8 writes.
    with open(path, "r", encoding="utf-8-sig") as f:
        return json.load(f)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("health", help="Gateway health, dispatch posture and Fabric ledger summary")
    sub.add_parser("jobs", help="List gateway jobs (mirrored from the factory runtime)")
    sub.add_parser("workers", help="List registered dispatch workers")
    sub.add_parser("operators", help="List Fabric operators with presence")
    sub.add_parser("ledger", help="Evidence Ledger summary and hash-chain verification")
    p = sub.add_parser("messages", help="List Fabric ledger messages")
    p.add_argument("--kind"); p.add_argument("--sender"); p.add_argument("--recipient")
    p.add_argument("--limit", type=int, default=20)
    p = sub.add_parser("handovers", help="List handover packets")
    p.add_argument("--status")
    p = sub.add_parser("reviews", help="List review requests")
    p.add_argument("--status")
    p = sub.add_parser("operator-register", help="Register operators from a manifest JSON file")
    p.add_argument("--file", required=True)
    p = sub.add_parser("operator-heartbeat", help="Heartbeat one operator")
    p.add_argument("--id", required=True); p.add_argument("--status"); p.add_argument("--capabilities")
    p = sub.add_parser("message-send", help="Send one Fabric message")
    p.add_argument("--kind", required=True); p.add_argument("--sender", required=True)
    p.add_argument("--recipient", required=True); p.add_argument("--subject", default="")
    p.add_argument("--body", default="{}")
    p.add_argument("--body-file", help="Read the JSON message body from a file (avoids shell quoting)")
    p = sub.add_parser("handover-create", help="Create a handover packet from a JSON file")
    p.add_argument("--file", required=True)
    p = sub.add_parser("review-create", help="Create a review request from a JSON file")
    p.add_argument("--file", required=True)
    p = sub.add_parser("review-resolve", help="Resolve an open review request")
    p.add_argument("--id", required=True); p.add_argument("--resolution", required=True)
    p = sub.add_parser("dispatch", help="Dispatch a READY job (operator route, most-memory worker)")
    p.add_argument("--job", required=True); p.add_argument("--worker")
    p = sub.add_parser("requeue", help="Requeue an ACCEPTED job to READY")
    p.add_argument("--job", required=True)
    p = sub.add_parser("receipt", help="Submit an execution receipt for a RUNNING job")
    p.add_argument("--job", required=True); p.add_argument("--sha", required=True)
    p.add_argument("--status", default="ACCEPTED"); p.add_argument("--owner")
    args = parser.parse_args(argv)

    if args.command == "health":
        return show(*call("GET", "/api/v1/health"))
    if args.command == "jobs":
        return show(*call("GET", "/api/v1/jobs"))
    if args.command == "workers":
        return show(*call("GET", "/api/v1/workers"))
    if args.command == "operators":
        return show(*call("GET", "/api/v1/fabric/operators"))
    if args.command == "ledger":
        return show(*call("GET", "/api/v1/fabric/ledger"))
    if args.command == "messages":
        query = "?" + "&".join(f"{k}={v}" for k, v in
                               (("kind", args.kind), ("sender", args.sender),
                                ("recipient", args.recipient), ("limit", args.limit))
                               if v is not None)
        return show(*call("GET", "/api/v1/fabric/messages" + query))
    if args.command == "handovers":
        query = f"?status={args.status}" if args.status else ""
        return show(*call("GET", "/api/v1/fabric/handovers" + query))
    if args.command == "reviews":
        query = f"?status={args.status}" if args.status else ""
        return show(*call("GET", "/api/v1/fabric/reviews" + query))
    if args.command == "operator-register":
        manifest = load_json_file(args.file)
        operators = manifest.get("operators", [manifest]) if isinstance(manifest, dict) else manifest
        results = []
        for operator in operators:
            status, payload = call("POST", "/api/v1/fabric/operators/register", operator)
            results.append({"id": operator.get("id"), "status": status, "result": payload})
            if not 200 <= status < 300:
                print(json.dumps({"status": status, "results": results}, indent=2, sort_keys=True))
                return 1
        print(json.dumps({"status": 200, "results": results}, indent=2, sort_keys=True))
        return 0
    if args.command == "operator-heartbeat":
        body = {"id": args.id}
        if args.status is not None:
            body["status"] = args.status
        if args.capabilities is not None:
            body["capabilities"] = [c for c in args.capabilities.split(",") if c]
        return show(*call("POST", "/api/v1/fabric/operators/heartbeat", body))
    if args.command == "message-send":
        if args.body_file:
            body = load_json_file(args.body_file)
        else:
            try:
                body = json.loads(args.body)
            except ValueError:
                print("message body must be valid JSON", file=sys.stderr)
                return 2
        return show(*call("POST", "/api/v1/fabric/messages",
                          {"kind": args.kind, "sender": args.sender,
                           "recipient": args.recipient, "subject": args.subject, "body": body}))
    if args.command == "handover-create":
        return show(*call("POST", "/api/v1/fabric/handovers", load_json_file(args.file)))
    if args.command == "review-create":
        return show(*call("POST", "/api/v1/fabric/reviews", load_json_file(args.file)))
    if args.command == "review-resolve":
        return show(*call("POST", f"/api/v1/fabric/reviews/{args.id}/resolve",
                          {"resolution": args.resolution}))
    if args.command == "dispatch":
        body = {}
        if args.worker:
            body["worker_id"] = args.worker
        return show(*call("POST", f"/api/v1/jobs/{args.job}/dispatch", body))
    if args.command == "requeue":
        return show(*call("POST", f"/api/v1/jobs/{args.job}/requeue", {}))
    if args.command == "receipt":
        body = {"result_sha": args.sha, "status": args.status}
        if args.owner:
            body["owner"] = args.owner
        return show(*call("POST", f"/api/v1/jobs/{args.job}/receipt", body))
    parser.error(f"unknown command {args.command}")
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
