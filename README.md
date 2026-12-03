# KERNEL+ Nexus v1 — local dispatch control plane

Offline, fail-closed job dispatch for KERNEL+ infrastructure. Zero spend:
Python standard library only, SQLite, existing local hardware, no paid
service, no hosted dependency, no outbound network calls.

## What this is

The missing dispatch operation for KERNEL+. Before v1 the gateway was
read-only: `dispatchAuthorized` was hardcoded `false`, there was no way to
register a worker, queue a job for dispatch, claim it, or post a receipt
back. v1 adds exactly that, inside the existing fail-closed design:

- **Gateway** (`gateway/nexus_gateway.py`, stdlib `ThreadingHTTPServer` on
  `127.0.0.1:8768`): worker registration + heartbeat, job list, dispatch /
  claim / receipt routes, and `dispatchAuthorized` **computed live on every
  health call** — gateway running, store integrity PASS, at least one worker
  with a fresh heartbeat, at least one READY job with dependencies met,
  policy `ZERO_SPEND`, valid operator bearer token.
- **Factory queue** (`factory/dispatcher.py`): lease-protected local-only
  queue with an operator-invoked requeue path (`ACCEPTED → READY` for a
  named job). No automatic requeue. No new handler kinds.
- **Worker** (`factory/worker.py`): the FieldOS worker loop, plus a
  non-fatal gateway heartbeat POST each cycle and a best-effort receipt
  forwarder that posts job outcomes back to the gateway. A failed
  heartbeat or forward never fails the worker cycle.
- **Lease**: dispatch lease is **1800s (30 minutes)** — the worker loop
  cadence is 900s, so the lease must cover a full cadence plus execution
  time. The factory's own 300s claim lease is unchanged (the drain
  executes within its own cycle).

## What this is NOT

- **Not a tender system.** There is no tender hunting, filtering, or
  proposal code in this repo, and none is planned for Nexus. Nexus
  dispatches infrastructure and apps-portfolio development jobs only.
  See `DEMO.md` for the one permitted mention: Nexus *can be shown* as a
  demo for manufacturing/automation tenders. That is a demo use-case,
  not a feature.
- **Not remote dispatch.** The gateway binds loopback only. Dispatch
  originates from the local operator (or a local worker claim). There is
  no remote fleet dispatch, no outbound network calls, no multi-tenant
  auth — a single local operator token, 32–256 chars, from the
  `KERNEL_NEXUS_TOKEN` environment variable.
- **Not a device controller.** Jobs are development work (contract
  artifacts, workflow packs). The dispatcher cannot run arbitrary shell
  commands, pull models, deploy, or mutate devices.
- **Not production-hardened.** See `gateway/docs/SECURITY.md`:
  single operator token (no per-device identity), unencrypted SQLite at
  rest, hash-chained audit log is tamper-*detection*, not a signed
  externally-witnessed log. Operator development service only.

## Layout

```
gateway/                 Nexus studio v4: gateway, projections, store, UI, tests
  nexus_gateway.py       Entry point (loopback :8768, --db ./.local/nexus.sqlite3)
  assets/                Operator UI (app.js, nexus.css, seed.js, ...)
  tests/                 Gateway + UI test suite (170 tests)
  docs/                  Security, roadmap, parity atlas, consolidation notes
  evidence/              Acceptance + audit evidence JSON
  android/               Offline Android WebView wrapper (build_offline.ps1)
factory/                 FieldOS commercial factory, dispatch-side files only
  dispatcher.py          Lease-protected queue + operator requeue
  worker.py              Worker loop + gateway heartbeat + receipt forwarder
  hb2_peer.py            Transport recovery (Pixel heartbeat peer)
  hb2_tick.py            Tick helper
  autoceralynx_lane.py   Capabilities lane (imported by dispatcher; unchanged since 17 Nov)
  autoceralynx-capabilities.v1.source.json   Lane capability registry (required at import)
  receipts/              Four acceptance receipts asserted by test_dispatcher.py
  candidates/            Two contract JSONs asserted by test_dispatcher.py
  test_*.py              Factory test suite (35 tests)
operator-dashboard.py    Read-only local status page (stdlib, :8769)
install.ps1              Windows: create the KERNEL-Nexus-Gateway logon task
DEMO.md                  Demo script + the tender-demo note (use-case only)
```

## Quickstart (Windows, ASUS operator host)

```powershell
# 1. Set the operator token ONCE (never commit it, never print it):
setx KERNEL_NEXUS_TOKEN "<64-char token generated locally>"

# 2. Create the logon scheduled task (fail-closed if no token):
.\install.ps1

# 3. Or run the gateway directly (new terminal, gateway dir):
python nexus_gateway.py --port 8768 --db ./.local/nexus.sqlite3

# 4. Read-only status page (separate terminal, repo root):
python operator-dashboard.py
# -> http://127.0.0.1:8769  (token stays server-side, never in the browser)
```

Health (from the gateway host, token in env — never echoed):

```powershell
$h = @{ Authorization = "Bearer $env:KERNEL_NEXUS_TOKEN" }
Invoke-RestMethod -Uri http://127.0.0.1:8768/api/v1/health -Headers $h
# resting state: status local-ready, dispatchAuthorized false,
# dispatch.blockers ["NO_READY_JOB"], eligibleWorkers 1
```

## API (all `/api/*` require Bearer + same-origin; see gateway source)

| Method | Route | Purpose |
|---|---|---|
| GET | `/api/v1/health` | Live `dispatchAuthorized`, blockers, worker/job counts |
| GET | `/api/v1/workers` | Registered workers + freshness |
| GET | `/api/v1/jobs` | Jobs (synced from runtime DB when configured) |
| GET | `/api/v1/jobs/next?worker_id=` | Atomic claim of next READY job (or idle) |
| GET | `/api/v1/events` | Hash-chained audit events + integrity verification |
| POST | `/api/v1/workers/register` | Register a worker (lane, host, memory, capabilities) |
| POST | `/api/v1/workers/heartbeat` | Worker heartbeat (freshness window 1800s) |
| POST | `/api/v1/jobs/{id}/dispatch` | Operator dispatch to most-memory worker (1800s lease) |
| POST | `/api/v1/jobs/{id}/receipt` | Receipt with `result_sha` + evidence (owner-checked) |

Negative checks (all verified in the live proof): wrong bearer → 401,
re-dispatch → 409, wrong-owner receipt → 409, bad `result_sha` → 409,
forged workspace `dispatchAuthorized: true` → 422.

## Verification (2 Dec 2026, ASUS DESKTOP-3TVBVAN)

- Factory suite: **35/35**. Gateway suite: **170 tests, 0 failures**.
- Live proof (2 Dec ~06:12 ACDT): `g3-workflow-packs` requeued →
  health flipped `dispatchAuthorized: true` with empty blockers →
  dispatched to `asus-3tv` → worker executed it (QA PASS) → receipt
  forwarded and accepted with matching `result_sha` → audit chain
  intact (dispatched + receipt events, hash-chained).
- Resting state after proof: 12/12 jobs ACCEPTED, 1 eligible worker,
  health `dispatchAuthorized: false`, blockers `[NO_READY_JOB]`.
- Live note at ship time (2 Dec, ~09:01 ACDT): the factory queue has
  since changed — `g3-workflow-packs` was requeued to READY at 08:59:27
  ACDT (not by this ship; cause not established here), so the factory
  shows 11 ACCEPTED + 1 READY. The gateway's own job table still shows
  12 ACCEPTED: g3's gateway row is `source='gateway'`, and runtime
  sync deliberately never clobbers gateway-owned rows, so the factory
  requeue is invisible to the gateway and its `dispatchAuthorized`
  stays false on its own view. The factory worker (alive, PID 24224)
  will claim g3 on its next drain tick via the factory path — normal
  factory behaviour, not a gateway dispatch. Gateway process (PID
  14868, since 08:31) was alive at ship time, port 8768 open, and it
  correctly rejected an empty bearer with 401.
- Lease change (2 Dec 08:26 ACDT): `DISPATCH_LEASE_SECONDS` 300 → 1800
  in `nexus_gateway.py`; dispatch-preference test strengthened to assert
  the 1800s lease; gateway restarted and re-verified healthy.
- This repo's file contents were verified byte-for-byte (SHA-256) against
  the ASUS originals for `nexus_gateway.py`, `dispatcher.py`, and
  `worker.py`, and byte-length verified for every other file.

## Deliberate fixes made while shipping v1

1. `gateway/README.md`: the line claiming "NO dispatch endpoints" is
   corrected — dispatch endpoints exist as of v1 (see API table above).
2. `gateway/android/app/src/main/assets/assets/app.js`: refreshed from
   `gateway/assets/app.js`. The Android-bundled copy predated the
   dispatch contract revision (it threw unless `dispatchAuthorized`
   was `false`); the only differing lines were that contract check.
   The Android build now bundles the current contract.

## Known stale docs (left as-is, flagged here)

- `gateway/docs/SECURITY.md` §5 says "no live control … no raw MCP
  dispatch" — that predates v1. v1 adds *controlled local* dispatch
  (operator bearer, leases, receipts, audit chain), still no remote
  fleet dispatch, no device discovery scans, no SSH/ADB execution.
- `gateway/docs/ROADMAP.md` predates the dispatch build; treat its
  "no dispatch" statements as superseded by this README.

## Excluded from this repo (deliberately)

- `KERNEL_NEXUS_TOKEN` value (operator env var on the ASUS only),
  `.local/nexus.sqlite3` and any `*.sqlite3` / `*.db` (live state, not
  code), `session.db`, receipts, `__pycache__`, `*.pre-*` backup files,
  the factory `staging/` and `candidates/` trees, and the older v3
  checkout (`kernel-execution-nexus` root). See `.gitignore`.
- The hosted Execution Nexus has no dispatch operation and is untouched.

## Zero-spend

Public GitHub repo (free), Python stdlib only, SQLite, existing hardware.
No paid plan, service, hosting, or subscription is required or used.
