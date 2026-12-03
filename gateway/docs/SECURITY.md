# Nexus v4 security, governance and commercial threat model

## Security posture

- Browser UI: local-first, escaped text, no third-party JS/CSS/fonts, CSP in hosted version, input size/type limits and blocked privileged job transitions.
- Local gateway: Python stdlib, SQLite WAL, `127.0.0.1` bind, 32+ character bearer token from the environment, constant-time comparison, same-origin browser requests, Content-Length admission, 2 MB cap, optimistic revision CAS, independent hash-linked local audit chain.
- Android: Kotlin `WebView` with bundled virtual HTTPS origin, only exact asset allowlist, no `INTERNET`, `LOCATION`, `SMS`, `RECORD_AUDIO` or Accessibility Service; mixed content and file URL access disabled; external URLs require a user gesture and open separately; native SAF handles JSON export/import.
- ZERO_SPEND: only the user's local resources and existing free tools, no metered API or hosted build fallback. No automated account mutations, payouts, calls, messages, deploys, merges or external worker execution.

## Limitations and high-priority blockers

1. **No user/tenant identity:** current gateway has a single local operator token, not production multi-tenant authentication or per-device cryptographic identity.
2. **Unencrypted SQLite at rest:** protect local file permissions and backups; plan protected device key storage, customer-managed encryption and key-rotation acceptance.
3. **Browser localStorage is not a commercial source of truth:** use the authenticated gateway for durable operator drafts; implement authenticated multi-device conflict/merge policy before production.
4. **No independent receipt verifier:** SHA-256 event chaining is tamper detection against accidental modification, not a signed externally witnessed audit log. A privileged local actor can rewrite both store and chain.
5. **No live control:** no device discovery scans, SSH/ADB execution, raw MCP dispatch or worker fencing. That boundary requires the owner authority registry and signed lease service.
6. **No commercial release verification:** accessibility, performance, privacy law, retention, customer deletion, platform QA, release signing and application security review remain open.
7. **No full Sites parity:** the registry consolidates known capabilities at UI level but has not imported all original Sites projects or validated user-visible parity.
8. **PWA service worker state on Android WebView:** no physical verification; bundled native assets are offline without it.

## Permission-boundary acceptance tests

Reject: requests without token; off-origin requests; stale `If-Match`; forged `verified=true`; protected production/enabled/retired stage values; credential-shaped keys; oversized or malformed data; path traversal; disabled external network in Android manifest.

Independent third-party penetration testing is not claimed. The local gateway is an operator development service only.

## Optional local Git adapter

When explicitly configured with `--repo-path`, the source collector invokes only fixed local Git read commands with `GIT_TERMINAL_PROMPT=0`, `GIT_OPTIONAL_LOCKS=0` and bounded subprocess timeouts. No remote fetch, push or repository-wide discovery is performed. The `GET /api/v1/source-head` endpoint requires the same bearer and same-origin restrictions as all gateway APIs. It reveals only source alias, local branch and commit SHA, never filesystem paths or credentials. This output cannot authorise job execution, a writer lease or source signing.
