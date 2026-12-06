# Nexus gateway v1.2 — cheap health probe (deployed to ASUS 4 Dec 2026, bound + dispatch-proven 6 Dec)

Built Fri 4 Dec 2026 by Brogan, approved by Adam ("build the cheap health
probe fix"). Fixes the authenticated-health hang diagnosed the same morning:
an authenticated `/health` ran the full dispatch state (hash-chain verify,
factory runtime sync with per-row upserts, fabric verify) on every call,
behind one lock with no timeout, on a RAM-starved box.

## What changed (only `nexus_gateway.py`; everything else is a byte copy of v1.1)

1. **New endpoint `GET /api/v1/ping`** — auth gate only, no store or runtime
   access. Returns `{"status": "ok", "service": "kernel-nexus-local",
   "version": "1.2", "uptime_s": <float>}`. Unauthenticated -> 401, same as
   `/health`. This is the probe the watchdog and the Universal Operator
   should use for liveness.
2. **Throttled runtime sync in `dispatch_state`** — `/health` now calls
   `sync_jobs_from_runtime_throttled()`: the factory runtime DB is re-read
   at most once a minute (`HEALTH_RUNTIME_SYNC_MIN_SECONDS = 60.0`).
   Between syncs the store's mirrored jobs are reused. The slow runtime
   read still runs without holding the store lock; concurrent callers in
   the window skip instead of piling up; a failed sync re-arms the retry
   and the error still propagates (fail-closed). `/jobs` and
   dispatch/claim still call the unthrottled sync, so dispatch always
   sees fresh jobs.
3. **`/health` response shape is unchanged** — same keys, same semantics;
   only the runtime re-read is throttled. Workers, jobs and integrity are
   still re-read fresh on every call.

## Provenance and hashes

- Source: `~/workspace/nexus-v1/gateway/nexus_gateway.py` (published v1.1,
  SHA-256 `7588610242d153e77181c9056f4b898b62d902cc4369d16e7ee2cffcc3bf5f79`).
- Candidate: `nexus_gateway.py` in this directory,
  SHA-256 `4fef6b0d748bfd062ddcd2aa9f73702ddf0974acb5b86923b2815d522225176d`.
- Sibling modules (`nexus_local_collector.py`, `nexus_unification.py`,
  `nexus_runtime_projection.py`, `nexus_logical_projection.py`) are
  unchanged copies; the candidate directory is self-contained and runs
  its own test suite.

## Tests (local, Python 3.12, stdlib only)

- Baseline v1.1 suite: **216 tests, OK**.
- Candidate suite: **226 tests, OK** — the same 216 plus 10 new tests in
  `tests/test_health_probe_v12.py` (5 store-level throttle tests, 5
  HTTP-level: ping 401/200/shape/speed, health shape unchanged, rapid
  health calls, health sees a runtime change after expiry).
- Run: `cd <this dir> && python3 -m unittest discover -s tests`

## Deploy (ASUS 3TV, live gateway PID 38108, task KERNEL-Nexus-Gateway)

Preconditions (check live before touching anything):
- SSH to the ASUS is reachable (it dropped 07:03–07:05, back at 07:05).
- **Python path — RESOLVED 07:14, task action is BROKEN.** uv replaced its
  managed Python: the task action's
  `cpython-3.14-windows-x86_64-none\python.exe` no longer exists; the only
  python.exe is `cpython-3.14.7-windows-x86_64-none\python.exe`. The
  running gateway (PID 38108) still holds the old image in memory.
  **The scheduled task cannot restart the gateway until its action is
  pointed at the 3.14.7 path** — any restart now would leave the gateway
  down. Re-read the task action live before deploying (another agent may
  have fixed it since 07:14).
- Record the live file hash (`certutil -hashfile ... SHA256`) — it must
  be the v1.1 hash above before replacing. (Confirmed 07:14: 75886102….)

## Precheck results (07:07–07:14 ACDT, took 7m08s — the box is very slow)

- Gateway task Running; listener 127.0.0.1:8768 owned by PID 38108.
- Unauth `/health` now **times out at 10 s** (7.67 s at 06:59, instant at
  05:53) — the gateway is barely responding even for 401s.
- RAM free recovered to ~1.55 GiB (from 797 MiB at 07:00).
- Worker heartbeat still stale since 06:19:02 (watchdog's domain).
- Live file hash confirmed v1.1 (75886102…), size 78,491 B, mtime
  2 Dec 19:05.

Steps:
0. **Fix the task action first** (new, required): point the scheduled
   task's Execute at
   `C:\Users\Front Desk\AppData\Roaming\uv\python\cpython-3.14.7-windows-x86_64-none\python.exe`
   (same arguments). Verify with a fresh read of the task action. Do
   NOT restart the task before this is done.
1. Back up the live file on the ASUS (e.g. copy to
   `nexus_gateway.v1.1.py` in the same directory).
2. Copy this candidate `nexus_gateway.py` over the live file (scp breaks
   on the space in "Front Desk" — send base64 over stdout in chunks and
   decode on the ASUS, or use RDC file transfer).
3. Verify the live file hash equals the candidate hash above.
4. Restart: Stop-ScheduledTask -> kill any lingering gateway PID if it
   survives -> Start-ScheduledTask. (Proven pattern; binds took ~5 min
   at 23:06 and ~18 min at 01:16 on 3–4 Dec — allow up to ~20 min.)
5. Verify: listener 127.0.0.1:8768, unauth `/health` -> 401 promptly,
   auth `/ping` -> 200 in well under 1 s, auth `/health` -> 200 within
   a few seconds, worker heartbeat fresh.

Rollback: restore the backed-up v1.1 file, restart the task the same
way, re-verify. The v1.1 file is also kept at
`~/workspace/nexus-v1/gateway/nexus_gateway.py` on Brogan's VM.

## Status

Built and tested 2026-12-04 ~07:11 ACDT. Precheck landed 07:14: live file
is v1.1, gateway is up (PID 38108) but barely responding (unauth 401
times out at 10 s), and the task action is broken (uv moved Python to
3.14.7). Deployment now needs the task-action fix first, then backup,
hash verify, restart, verify, with v1.1 rollback ready. Awaiting Adam's
go-ahead to deploy.

Update 07:23 (Fabric assessment chat): the missing-python theory is DEAD
— the unversioned path is a junction to the 3.14.7 install and the task
DOES launch python.exe processes that sit at ~0 CPU and never bind.
Prime suspect is now RAM starvation/paging, with RAM relief authorised.
So the task-action fix (Step 0) is CONDITIONAL: verify the path live
first; if it resolves, skip the action edit and go straight to backup +
deploy + restart. Awaiting the live Step 1 check to settle it.

DEPLOYED 07:34 ACDT: task action NOT edited (Step 1 proved it launches
fine). Stop-ScheduledTask + 60 s killed zombie PID 39624; backup
nexus_gateway.v1.1.py created (75886102…); v1.2 staged via scp to
C:\Windows\Temp and copied into place (live hash 4fef6b0d… verified);
task restarted 07:34:24, new process PID 39276, no listener yet at
07:34:33 (expected). Verification cron
gateway-v12-after-check-2026-12-04 runs once at 07:55 ACDT (read-only).
Rollback: restore nexus_gateway.v1.1.py, restart the task.

VERDICT 08:03 ACDT (check ran ~29 min after restart): NOT BOUND.
No listener on 8768, unauth /health "Unable to connect". Live file
still v1.2 (4fef6b0d…). PID 39276 alive with correct v1.2 args but
~0.047 s CPU in ~25 min, 1 thread, 7.95 MB — never bound. Same failure
mode as the v1.1 launchers. The v1.2 fix cannot help until the process
binds. Next: Adam's call — wait and re-check, or reboot the ASUS.
