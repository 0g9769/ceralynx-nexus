# Nexus v4.2 — Source-backed Site Capability Atlas

## Completed engineering

- New Python-standard-library `site_parity_scan.py` reads a **local, authorised HTML file without executing its script or initiating network requests**.
- Emits deterministic `kernel-nexus-site-source-audit/v1` JSON, exact original file SHA-256, evidence line/column, literal HTML controls, and bounded static code-pattern signals.
- The Site Convergence UI includes a responsive source-backed atlas, explicit source-only status, local JSON import/export, duplicate-hash blocking, and zero inherited authority.
- Both bundled web and Android assets include the same atlas script; the PWA cache includes it for offline use.
- Failure-closed input validation; bounded source size (2 MiB), row count (300), import manifest (256 KiB), and local source IDs. No old Sites have been unpublished, modified, or retired.

## Historical original sources inspected

| Original HTML | SHA-256 | Literal HTML controls | Static code signals |
| --- | --- | ---: | ---: |
| `KERNEL_Site_Foundry_v0.1.html` | `99ab556570bf72bc245677461a42d65fd9fed4fa59862b72e34582e2419a44dd` | 23 | 4 |
| `KERNEL-plus-execution-control.html` | `4b047430479109b141f7d3d15b5ce1ab2a024fdddd57a5e345ccf0241eaeee7c` | 3 | 3 |

These are recovered historical exports, not authenticated live Site publication revisions. The scanner intentionally misses dynamically rendered UI controls. Signals such as `localStorage`, event handlers, and export code are **static observations only**, not verified working features. Review the original source and run full browser parity before claiming consolidation.

## Scan another authorised Site export

```bash
python site_parity_scan.py /path/to/owned-site-export.html \
  --source-id owned-original-site-v1 \
  --output /path/to/site-source-audit.json
python -m unittest -q tests.test_site_parity_scan
node tests/test_site_parity.js
```

Use the **Sites Convergence → Import local HTML audit JSON** action. Imports remain local and cannot confer trust or run legacy code.

## Migration acceptance gates (all block retirement)

1. Source authenticated: confirm canonical Site project ID, deployed revision, owner, exact export hash and permissions.
2. Coverage: identify old *runtime* routes, forms, event handlers, storage and workflows; compare against Nexus behavior, not just count elements.
3. Data: export, hash, reconcile and dual-run records with versioned provenance and rollback snapshot.
4. Device QA: desktop, Pixel 9a, S21, keyboard, accessibility, offline, import/export and restoration.
5. Security: no inherited Site authority; independent lease, permissions, privacy, licence and ZERO_SPEND verification.
6. Owner sign-off, non-destructive rollback, only then separately authorised publication switch.

## Honest status

- `sourceReviewed=true` means only these supplied static files were inspected.
- `sourceAuthenticated=false`, `runtimeTested=false`, `newSiteParityVerified=false`, `dataMigrationVerified=false`, `ownerApprovedRetirement=false` remain explicit.
- No new Android APK, app signature, or on-device v4.2 acceptance is implied by this source change.
- The v4.1 predecessor exact-source debug APK was independently hash-checked on the offsite Windows builder (SHA-256 `ceadb5aa49108baca381a829f36b530f266b26903a792aadfb9db0b4ab2ee1a7`), **debug signed and not device verified**.
## v4.2.1 Android packaging fix

Exact bundled JS was added to the origin-isolated Kotlin `allowedFiles` map; export uses native Storage Access Framework bridge when present. `tests/test_android_asset_contract.py` catches HTML/script/allowlist divergence. **Five local static Android contract tests passed**, not a substitute for an APK rebuild or device QA.
