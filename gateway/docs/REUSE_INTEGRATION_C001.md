# Nexus C001 — canonical portfolio + Dataset Foundry read-only source bridge

**State:** isolated draft, upstream Nexus PR #1866, ZERO_SPEND, source-only.
**Purpose:** make existing capabilities visible without inventing a second inventory, worker scheduler, Dataset database or operator authority.

## Reused source authorities

1. \`config/governance/control-surface-family-snapshot.v1.json\`: existing OpsNode control-surface family snapshot (historical).
2. \`config/governance/consolidation-transfer-ledger.v1.json\`: explicit migration/retention/rollback plans (historical).
3. \`config/governance/superapp-topology.v1.json\`: separate operator / durable-state / execution authorities.
4. Dataset Invention Foundry v2.4 ZIP: pre-existing external source archive, imported by operator via explicit local path only. Only the embedded \`RELEASE_v24.json\` metadata is presented. The archive bytes are hashed and the ZIP is CRC checked; no source code is executed and no files are extracted.
5. Optional Dataset Foundry v2.2+ SQLite registry: read-only aggregates on the existing \`sources\`, \`review_claims\`, \`inventions\`, \`experiments\` and v2.4 gate tables, if present. No titles, URL paths, notes, claims, text or records are exported.

## Implementation

- \`nexus_unification.py\`: stdlib-only allowlisted local-source inspection, SHA-256 provenance, bounded ZIP validation and SQLite summary.
- \`nexus_gateway.py\`: authenticated GET \`/api/v1/unification\`, same loopback origin and bearer session as other Nexus endpoints. Returns 503 if source absent/invalid; does not mutate workspace or trust state.
- \`assets/app.js\` and mirrored Android WebView bundle: Evidence Atlas and Sites Consolidation panels reveal local canonical registry and optional Foundry metadata on explicit user action.
- \`tests/test_unification.py\` and \`tests/test_unification_http.py\`: positive and negative regression cases, including role separation, transfer identity, symlink denial, ZIP traversal, source conflict, read-only SQLite and bearer/origin access.

No new dependency, hosted runner, paid API, background worker, command transport, external network call or scheduled job.

## Launch on an owned machine

From the Nexus Studio v4 directory, create a local 32+ character bearer token (do not put it in repository files), then launch:

\`\`\`bash
python nexus_gateway.py --port 8768 --db ./.local/nexus.sqlite3 \
  --repo-path /owned/kernel-plus-server \
  --foundry-archive /owned/kernel_dataset_invention_foundry_v24.zip \
  --foundry-db /owned/foundry-v22-plus.sqlite3
\`\`\`

\`--foundry-archive\` and \`--foundry-db\` are **optional**. The latter must point to the owner's real local registry and must be omitted if unknown. No private URL, password, auth key or crawl permissions are accepted from the browser. The shell continues to be useful when the Foundry source is absent, but must display *not supplied*, not fabricate live state.

Open the loopback Nexus site, authenticate in Settings, and press **Inspect canonical source** in Evidence Atlas or Sites. The inspected payload remains transient in memory. **Export read-only source projection** downloads an informational packet; it cannot certify or retire anything.

For offline CLI inspection:

\`\`\`bash
python nexus_unification.py --repo /owned/kernel-plus-server \
  --foundry-archive /owned/kernel_dataset_invention_foundry_v24.zip
\`\`\`

## Evidence from archived Foundry release (not runtime certification)

Google Drive's archived \`kernel_dataset_invention_foundry_v24.zip\` (304,528 bytes, 285 entries) was fetched as raw bytes on 2026-11-18. Its SHA-256 matched the v2.4 receipt:

\`c671453cdcb3ce84abee56012dd5ac320efce2c4f26c823abd7652e6dd7bddba\`

The embedded v2.4 manifest reports 122 source URL/title/hash metadata records and 122 neural vectors **at last observation**, 59 tests, no new APK, and **unattended crawler not certified**. A CRC pass and matching SHA do **not** independently verify the source licence, crawler security, Android app state or live record count.

The older phone screenshot displayed Dataset Foundry v2.2. That is not evidence of v2.4 being installed or fully functional.

## Contradiction and source authority rules

- The repo's historical transfer gate \`READY\` is presented as \`reportedGate\`. It does **not** become \`parityIndependentlyVerified\` or \`retirementAuthorized\`.
- Same-family grouping is a **candidate overlap**, not a product merger decision. \`Deal Radar\`, \`AUTOSHOP\`, \`MARS\`, DCF and other distinct domain products retain their own product data.
- OpsNode owns canonical registry/evidence/decisions. KERNEL Fabric owns workers/leases/receipts. The source-owned operator/Nexus may render this information but cannot assume either role.
- Drive source release archive, GitHub snapshot and local SQLite observations have different provenance. Never sum unrelated catalogue counts or label snapshots as actual runtime completions.
- No extra MCP tool is registered from this UI. The existing private plugin stack must be separately admitted using principal/permission/call-audit evidence.

## Acceptance commands

\`\`\`bash
python -m unittest discover -s tests -p 'test_unification*.py' -v
python -m unittest discover -s tests -p 'test_*.py' -q
node --check assets/app.js
\`\`\`

Required independent release acceptance: actual exact-branch tests on an owned host, desktop and Android browser UI journey, Android \`:app:assembleDebug --offline\`, device install with source digest, deterministic export and rollback/restore, owner-signed review. This branch does not satisfy those gates merely by existing.

## Remaining integrations, ordered by compounding leverage

| Priority | Source candidate | Canonical action | Hard gate |
|---|---|---|---|
| P0 | Nexus #1866 + operator shell | convergence module, not independent state engine | current-head UI parity and licence |
| P0 | Dataset Foundry ZIP/SQLite | read-only import now; later revisioned immutable data adapter | licensed content, crawling transport, mobile acceptance |
| P0 | Native MCP #1799/#1865 + Private Plugin Foundry #1816 | one capability discovery + call ledger | caller identity, signed grants, replay safety |
| P0 | Work C081 #1860 + KAS + AutoCERALYNX | use canonical Store / fenced leases and receipts | exclusive writer lease and physical end-to-end proof |
| P1 | CDIE/Source Catalog #1811/#1850 | one shared bounded provenance adapter | dedup, rights, independently verified source |
| P1 | FieldOS + App factory #1793/#1845 | one source-hashed build/release adapter | resource reserves, signer, device acceptance |
| P1 | Commercial Foundry #1807 + Opportunity OS | one evidence-to-outcome projection | no fabricated sales, consent/billing gate |
| P1 | OMEGA / Model Mesh | one model inventory and benchmark view | real executable model, thermal/storage limits |
| P2 | Network Sentinel / SENTRY / DayBreak | shared telemetry and release assurance projection | revocable consent, privacy, device isolation |

**Explicitly not achieved:** production Sites migration, original retirement, new Nexus signed APK, automatic tool calls, distributed device control, verified revenue, real network crawling, independent mainline CI.
