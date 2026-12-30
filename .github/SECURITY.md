# Security Policy

## Reporting a vulnerability

**Do not open a public issue for a vulnerability.**

Use GitHub private vulnerability reporting: go to this repository's
**Security** tab → **Report a vulnerability**. That opens a private advisory
only the maintainer can see. (Maintainer: enable it once per repo under
Settings → Advanced Security → Private vulnerability reporting.)

Include, if you can:

- Affected version / commit SHA
- Minimal reproduction steps or proof-of-concept
- Impact: what an attacker gains, and what they need first
- Any suggested fix

Please redact real secrets/tokens from reports; describe their shape instead.

## Scope

In scope: code in this repository, its release artifacts, and its GitHub
Actions workflows. Out of scope: third-party services, social engineering,
and denial-of-service against infrastructure we don't operate.

## What to expect

- Acknowledgement when the report is read; this is a sole-trader project,
  so timelines are best-effort, not SLA-backed.
- Fixes land fail-closed: a security fix that needs a paid service or
  weakens offline operation will be redesigned, not shipped as-is.
- Credit in the advisory/release notes if you want it.

## Supported versions

Only the latest release / `main` receives security fixes. There is no
backport branch policy yet; pinning an old version means owning its risk.
