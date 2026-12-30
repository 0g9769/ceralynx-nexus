# Copilot / AI agent instructions — CERALYNX (KERNEL+ / AutoCERALYNX)

These rules bind any AI assistant working in this repo. They are not
suggestions; where they conflict with a generic best practice, these win.

## Hard rules

1. **NEVER request Copilot code review** — not on any PR, any repo, any lane.
   It burned 1,422.74/1,500 monthly AI credits on 8 Dec 2026. Local test
   proof only. Never add Copilot as a reviewer or enable automatic review.
2. **ZERO_SPEND is hard.** No new paid or metered service, API, runner size,
   or dependency with a billing tail without explicit approval naming the
   cost. Free tiers only with hard caps that fail closed at quota — never
   silent overage. If exact cost/credit burn is unknowable, say so before
   acting and offer the zero-burn alternative.
3. **Fail-closed, always.** KERNEL+ is offline-first workflow execution:
   on doubt, deny/stop and surface evidence. Never auto-approve privileged
   actions, never weaken tenant/principal isolation, version fencing, or
   tamper-detectable event chains for convenience.
4. **No secrets in code, issues, PRs or logs.** No tokens, keys, passwords,
   personal data, or customer code in prompts to free-tier AI services.
   Redact first, describe shape instead.
5. **Evidence over claims.** "Done" means a test command and its output, a
   hash, a log excerpt, or a screenshot. Never fabricate evidence records,
   test results, or immutable runtime job files.
6. **Small, reversible changes.** One concern per PR, a stated rollback,
   local tests green before pushing. Prefer deleting complexity to adding
   a dependency; stdlib/local first, third-party last.

## Engineering defaults

- Offline/local-first: the feature must work with no network, or degrade to
  a clear stopped state — never a silent cloud fallback.
- Durable state in SQLite where persistence is needed; no in-memory-only
  state for anything that must survive a restart.
- Least-privilege tokens and workflow permissions (`contents: read` unless
  a job proves it needs more).
- Public-repo security features (Dependabot, CodeQL, secret scanning,
  push protection) are free — use them. The same features on private repos
  are paid GitHub Advanced Security — do not enable them there; use local
  scanners instead.
- "aC" means AutoCERALYNX, never AutoCAD.

## Communication

Raw and direct: state what passed, what failed, and what is unproven, with
the evidence attached. No sugarcoating, no filler. If blocked on a human
gate (money, mail, identity, deletion), name the exact tap needed and stop.
