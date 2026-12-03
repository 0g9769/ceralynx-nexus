# KERNEL+ Execution Nexus — Studio v4.2 (2026-11-18)

**Status:** implemented additive engineering candidate; **NOT** a deployed Sites revision, signed Android APK, live worker controller or commercial product.

A human-first offline operating shell for KERNEL+ / CERALYNX. It consolidates redundant user-interface and planning functions across earlier ChatGPT Sites projects while **preserving those originals**. ZERO_SPEND is fail-closed; no third-party telemetry, SaaS, metered APIs, workers, outreach, purchases, publishing or account mutation.

## Delivered source

- **Premium responsive web/PWA UI:** `index.html`, `assets/nexus.css`, `assets/app.js`, `assets/seed.js`, `manifest.webmanifest`, `sw.js`; one-file `KERNEL-Nexus-v4-standalone.html` for local browser review.
- **12 working operator modules:** Overview; Missions; Fleet; Tool Forge; Sites Consolidation; Evidence Atlas; Release Lab; Revenue; Assurance; 50 Upgrades; Activity/Export; Settings. Each module is navigable, filterable or supports relevant local operator actions.
- **Historical JSON conversion adapters: original KEX ledger and Site Foundry inventory exports can be imported as non-authoritative, SHA-256-deduplicated local archives; original files and stage authority are never overwritten.
- **Real source inventory:**** 20 authenticated *historical* observations from GitHub, RDC and Nexus API, imported as read-only provenance, plus 18 related Sites integration candidates. Only three artifacts had source/text reviewed in this tranche; the remainder need original source before full migration.
- **Opt-in source freshness:** `nexus_local_collector.py` reads only an explicitly configured local Git repository HEAD via a bearer-auth loopback API; no fetch, device scan, remote-main claim or dispatch.
- **Durable optional local gateway:** `nexus_gateway.py` is a Python stdlib HTTP/SQLite service. Bearer session required; loopback bind only; optimistic revision conflict detection; hash-linked local events; secret/protected-transition admission checks; explicit GET/PUT interface, plus v1 dispatch endpoints (worker register/heartbeat, job dispatch/claim/receipt) — see the repo-root README. v1.1 adds the KERNEL Operator Fabric v0.1 (operator registry, hash-chained message ledger, handovers, reviews — the gateway stays the job execution authority; the Fabric never dispatches) and `POST /api/v1/jobs/{id}/requeue`.
- **Android packaging project:** `android/` contains native Kotlin activity with origin-isolated bundled assets, intentional denial of external permissions, Android SAF JSON import/export, target SDK 36 and AGP 9.3.0. Native v4 predecessor debug APK **built on an owned Windows host** at `f24324e4`, but the v4.1 exact-source APK is **not yet built, installed or verified**.
- **Backlog:** 50 distinct engineering tranches, each with a measurable acceptance condition; all begin planned.

## Run the local site — ZERO_SPEND

```bash
cd kernel_nexus_v4
python -m http.server 8767 --bind 127.0.0.1
# Open http://127.0.0.1:8767/index.html
```

This serves a browser-local experience. `KERNEL-Nexus-v4-standalone.html` is an alternate single-file review copy; browser privacy protections can prevent persistent storage from file URLs, so the local server is preferred.

## Run an authenticated durable SQLite gateway

```bash
cd kernel_nexus_v4
export KERNEL_NEXUS_TOKEN="$(python -c 'import secrets; print(secrets.token_urlsafe(40))')"
python nexus_gateway.py --port 8768 --db ./.local/nexus.sqlite3 --repo-path /path/to/owned/git/checkout --repo-alias "KERNEL+"
# Open http://127.0.0.1:8768/index.html
# Settings > Optional local SQLite gateway > paste token > Authenticate > Save to SQLite
# Evidence Atlas > Read local Git HEAD (only if an explicit --repo-path was configured)
```

No token is printed or saved by the gateway. Never expose its loopback listener publicly. Use an authorised local SSH tunnel if controlling it from a second owner device; **this package does not establish tunnels**. Browsing the static UI is not authentication. Saving the local operator workspace is **not** independent verification of work, a writer lease or device execution authority. The gateway's SQLite data is unencrypted at rest; keep it on a protected owner-controlled filesystem.

## Tests

```bash
node --check assets/app.js
python -m unittest -q tests.test_gateway
node tests/test_legacy_migration.js
python tests/test_ui.py  # separate browser runner with free Playwright/Chromium installed
python -m unittest discover -s tests -p "test_*.py" -q
```

`tests/test_ui.py` exercises desktop and Pixel-sized Chromium paths by assembling the same CSS/JS into a browser document. Headless local URL navigation was blocked by the testing environment; the UI assets and operator interactions were nevertheless executed. PWA install/offline fetch and native Android WebView behavior require separate device tests.

## Source integrity and evidence

- GitHub canonical base observed in v3: `fe85862d364792a7c18b42608e04fa0b28a1056c` (18 Nov 2026). **Do not assume it remains current.**
- GitHub CI capture: last ten run records contain two successes, eight failures; exact heads vary; this is not a production acceptance set.
- Remote Desktop observed: seven connections, three online at capture; none is admitted as a verified worker by the v4 UI.
- Nexus connected API observed zero jobs and zero receipts. The eight KEX starter jobs are **local templates**; they are not connected API jobs.
- Off-site Windows QA for v3: 15/15 tests passed at source PR #1866 feature branch; this is not v4 Android QA.

## Consolidation policy

- **Absorb capabilities, not authority.** The user-facing shells and shared data models merge here. Existing Sites projects are not deleted, unpublished, overwritten or asserted redundant until source inventory, data migration, UI parity, independent tests, rollback and user signoff.
- Every Site candidate has a target module, inspection state, evidence rationale and exportable handoff packet. Local operator mappings may be saved as *scoped* but never as *retired*.
- Commercial release remains blocked pending independent security, privacy, licence, offline/app compatibility, accessibility, Android signing/physical QA and robust multi-user authentication.

See `docs/CONSOLIDATION_MATRIX.md`, `docs/SECURITY.md`, `docs/ANDROID_ACCEPTANCE.md` and `docs/ROADMAP.md`.

## Native build receipt and exact revisions

A Windows self-hosted `--offline` build succeeded for the v4 predecessor SHA `f24324e40f69555ffbcfff1d56de854f8b28da25` on DESKTOP-3TVBVAN. Debug APK size: 948,660 bytes; SHA-256: `b4434a6d3a0de315e0abda72e5c656ab9d5b52ba85d4995cc39881e148a120d4`; signer DEBUG_ONLY. This is NOT acceptance evidence for the subsequent v4.1 Git-source and legacy-migration changes or any physical device. The earlier concurrent Windows backend run was not successful because the browser test module imported unavailable Playwright and local test HTTP had 3-second read timeouts during Gradle load. Those compatibility issues have been corrected in the v4.1 source; independent rerun is required.

## v4.2 source-backed Site Capability Atlas

A deterministic, read-only static HTML scanner, SHA-256 source evidence, and import/export atlas are implemented in both PWA and Android assets. Run `python -m unittest -q tests.test_site_parity_scan` and `node tests/test_site_parity.js`; see `docs/SITE_PARITY_ATLAS.md`. This does not prove feature parity or permit Site retirement.

## Canonical reuse adapter — C001 (separate stacked draft)

The optional source bridge `nexus_unification.py` adds an authenticated, read-only `GET /api/v1/unification` through the existing loopback gateway. It reads the pre-existing canonical ControlSurface family/transfer/superapp registry and optionally an *explicitly supplied* Dataset Foundry v2.4 source ZIP and SQLite registry. It does not create a new canonical dataset, promote any claim, expose Foundry content or run a worker.

Run with `--repo-path /owned/kernel-plus-server` and optional `--foundry-archive /owned/kernel_dataset_invention_foundry_v24.zip`, `--foundry-db /owned/foundry.sqlite3`. In Nexus, authenticate the local gateway and use **Inspect canonical source** in Evidence Atlas or Sites Consolidation. Source ZIP digest and SQLite table aggregates remain historical/local observations, not independent proofs. See `docs/REUSE_INTEGRATION_C001.md` for detailed boundary and acceptance.

**Verification:** the new Python test cases are source-present, not independently accepted until run on the exact stacked branch. JavaScript parses; Android and web bundled JS are byte-identical. This does not alter the v4.1 Android release gate or certify deployment.

## Canonical local KERNEL execution observation (integrated, still non-authoritative)

The fleet page can now inspect *actual* local KERNEL runtime SQLite state by connecting
the bearer-authenticated, localhost-only Nexus gateway, explicitly started with
`--runtime-db /path/to/owner/kernel.sqlite --runtime-alias pixel9a`. The runtime DB
must be supplied by its owner, and only a read-only SQLite URI is opened. The source
event hash chain is recomputed independently and bounded job/worker metadata is
projected without raw payloads, worker private metadata, bearer tokens or file paths.

The local database's `DONE` and `ONLINE` are **reported states**, not proof
of genuine device-side work, cryptographic identity or physical hardware execution.
The separate Nexus MCP registry remains unlinked, the read-only route does not
create MCP jobs; dispatch/receipt promotion happens only through the v1 gateway dispatch endpoints (operator bearer, leases, audit chain), not through the MCP route. Unknown schema,
truncated/corrupt chain, invalid symlink, unconfigured source, bad Origin, and bad
bearer tokens fail closed. The gateway also refuses operator workspace writes if its
own event history has been tampered with or removed.

Local validation:
```sh
cd apps/kernel-execution-nexus/studio-v4
PYTHONDONTWRITEBYTECODE=1 python -m unittest discover -s tests -p 'test_*.py' -q
node tests/test_legacy_migration.js
node tests/test_site_parity.js
node --check assets/app.js
cmp assets/app.js android/app/src/main/assets/assets/app.js
```
Run the gateway only on an owner-controlled localhost with a unique
32–256 character `KERNEL_NEXUS_TOKEN`; keep all tokens and databases outside
the repository. The page is a bounded observer, not a signed runner/verifier.

## The separate KERNEL logical-fleet ledger

A second optional **read-only source projection** is available with
`--logical-db /path/to/.kernel-plus/logical-fleet/backlog.db` and
`--logical-service-root /path/to/termux/var/service`. It queries the existing
KERNEL logical-fleet task/worker schema without copying payloads, changing
task states or touching any process. The Fleet page now distinguishes
the AutoCERALYNX intake queue from the larger logical backlog.

This adapter reports heartbeat age (180s freshness threshold), registered
worker arguments versus local procfs as a *limited* process observation and
the operator's explicit runit `down` sentinel. A historical `ONLINE` or
`IDLE` value cannot masquerade as a currently attested worker.
Task DONE/FAILED counts are reported rather than validated external effects.
SQLite `quick_check` is not cryptographic event-chain verification.
Neither source is merged into the empty Nexus MCP job registry.

Both `/api/v1/runtime-observation` and
`/api/v1/logical-fleet-observation` require authenticated loopback access;
unconfigured sources or malformed schemas return 503. All write operations
are forbidden for these observations. No worker restarts, scheduler changes,
lease bypasses, automated API calls or public endpoints are introduced.

Synthetic and negative acceptance:
`python -m unittest discover -s tests -p 'test_logical_fleet_observation.py' -v`
plus the full Studio suite. Release acceptance also requires live owner-device
probes, operator-protected token storage, rollback verification and independent
device-side receipt confirmation before promoting execution claims.

## Connected Android observer permission contract (pending APK acceptance)

Android's previous entirely offline packaging deliberately lacked INTERNET
permission. A local Nexus *read-only* connection requires the Android INTERNET
permission, so the currently experimental packaging candidate requests it and
uses a network-security configuration which disallows global cleartext and only
permits literal loopback 127.0.0.1/localhost for HTTP. The native Java/Kotlin
bridge uses a fixed port 29768, exact GET-only route allowlist, owner-entered
in-memory bearer token, Proxy.NO_PROXY, disabled redirects, bounded responses
and no remote WebView navigation. This is a deliberate **permission-surface
increase** despite the narrow code-level allowlist; Android's INTERNET
permission is platform-wide and must be reviewed independently before release.
No claim is made that static tests guarantee network isolation or that an APK
has compiled/installed.

The native app's virtual https asset origin cannot directly fetch the host
HTTP loopback service. Therefore observation GETs are bridged through the
native allowlisted method; browser-mode Nexus still uses same-origin gateway.
Native app workspace mutation is explicitly disabled, with user-controlled
JSON export remaining available.

A Nexus observer runs on the **same Android device** as the connected app.
It intentionally does not connect to a LAN worker or remote-host gateway.
The mobile security contract and real-device QA must be verified before any
commercial distribution. An offline no-INTERNET variant remains an optional
future hardened distribution choice; do not claim one is presently shipped.

## Reusable no-Gradle Android SDK direct builder

`android/build_direct_sdk.ps1` is a ZERO_SPEND, Windows self-hosted fallback
for a blocked Gradle dependency/cache filesystem. It requires an exact clean
Git worktree SHA, locally available SDK platform, Android build-tools 36,
Android Studio's Kotlin CLI, JDK 21 and an owner-local debug keystore. It
runs AAPT2 resources/package, Kotlin JVM compilation, D8, ZIPALIGN and
APK signature verify, then emits a SHA-256 build receipt. It performs no
online dependency resolution, grants no platform permission and never
uses a GitHub-hosted runner.

Example from the Android directory in an exact HEAD checkout:
```powershell
./build_direct_sdk.ps1 -ExpectedHead '<40-char-Git-HEAD>' -CompileSdk 36
```
`-CompileSdk 35` is permitted solely for **provisional debug toolchain
diagnostics** while the exact API36 platform is unavailable. A compile-35
artifact is explicitly marked provisional; it is not certified release
acceptance for a targetSdk36 Nexus application. A real install, launch,
UI QA, independent signed execution and proper production release keystore
are still required. The builder is not a way around those gates.
