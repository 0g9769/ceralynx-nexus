# KERNEL Operator Fabric v0.1 — Offline Design Constraint and Gap Register

Total outcome set by Adam (Wed 2 Dec 2026, 19:06 ACDT, authorised under
zero_spend): ChatGPT + Brogan + KERNEL+ must get the autonomous
infrastructure and local network into a fully operational decentralised
network, no longer reliant on wifi or internet, able to do ALL the same jobs
and tasks offline that are currently done with internet.

This file is the honest register: what already works offline, what still
depends on the internet, and the local replacement or fallback designed for
each gap. Nothing here silently keeps an internet dependency for core
operation.

## Offline design principles (Fabric v0.1)

1. Core operation works with zero network beyond loopback and the LAN:
   operator registration, presence/heartbeat, capability manifests, messages,
   handover packets, review requests, execution receipts, dispatch, requeue
   and ledger verification.
2. No core path calls a cloud API. The gateway makes no outbound calls.
3. State is local SQLite. The Fabric Evidence Ledger (hash-chained
   `fabric_messages`) is the evidence of record. Cloud stores are backups or
   mirrors, never the only copy.
4. Every operator has a local fallback identity: chatgpt-01 falls back to
   local-models-01; brogan-01 falls back to the local CLI/SSH path (gap G-1);
   autoceralynx-01 IS the local factory worker.
5. Presence is relayed, never assumed. chatgpt-01's presence is relayed by
   brogan-01 and marked as such in its manifest detail, because the hosted
   Nexus connector is read-only and cloud-hosted.

## Already offline-capable (verified 2 Dec 2026)

- Nexus gateway: stdlib Python, loopback 127.0.0.1:8768, SQLite store,
  bearer auth, no outbound calls.
- Fabric registry, ledger, handovers, reviews: same store, same loopback.
- FieldOS worker: 15-minute loop, SSH to the Pixel over LAN, SQLite
  session.db, dispatcher, receipts. LAN-only.
- Bridge CLI (`fabric_bridge.py`): stdlib urllib to loopback only.
- OMEGA receipts/export services (8767/8777 on the ASUS LAN address):
  LAN-only.
- Ollama (port 11434) on the ASUS: local inference exists; no operator is
  wired to it yet (gap G-7).

## Offline gaps

### G-1 — Brogan's control path to the ASUS is the cloud RDC relay
- Dependency: Remote Desktop Commander hosted MCP server
  (mcp.desktopcommander.app) — internet-hosted. If the internet drops,
  Brogan cannot reach the ASUS at all, even though the gateway and the
  Fabric keep running locally.
- Local replacement/fallback (designed, NOT built): direct LAN control —
  the ASUS restricted SSH port 18022 (recorded 1 Dec, never verified live
  from this VM), WinRM over LAN, or the KMCP TLS relay (192.168.1.31:8875,
  previously tested, not listening at last check).
- Next step: verify port 18022 from the LAN and establish a local SSH
  control channel as the offline fallback; keep RDC as the online primary.

### G-2 — ChatGPT is cloud-only
- Dependency: chatgpt-01 (reasoning, engineering, review) and the hosted
  Nexus connector (read-only, cloud-hosted) both need the internet. Offline,
  ChatGPT cannot reason, dispatch, or even be reached.
- Local replacement/fallback (designed, NOT built): local-models-01 —
  ollama on the ASUS with the local models already on disk — as the offline
  reasoning fallback. The Fabric registry already carries its capability
  manifest (`inference`, `classification`, `health-monitoring`).
- Next step: an ollama-backed operator that registers, heartbeats, and takes
  review/classification work through the Fabric.

### G-3 — Custom GPTs and plugins are hosted by OpenAI
- Dependency: the two private GPTs (and any new ones built before 11 Dec)
  and their plugin migrations are hosted by OpenAI. Offline, none of them
  run.
- Local replacement/fallback (designed, NOT built): local equivalents as
  versioned skill packs in the repo (BOOTSTRAP.md, AGENTS.md, SKILL.md,
  TOOL.md, CAPABILITIES.json — the agent-pack structure ChatGPT proposed),
  invoked through the bridge CLI and the Fabric, not through OpenAI hosting.
- Note: the GPT archive on Google Drive is cloud too; the Fabric ledger is
  the local record of what was built.

### G-4 — GitHub as the code remote
- Dependency: pushes/pulls and the Nexus v1 ship target (0g9769/ceralynx-nexus)
  need GitHub.
- Local replacement (policy, already true in practice): the ASUS Nexus
  checkout and the Pixel control repo are the offline sources of truth;
  GitHub is a mirror. Nothing is committed yet; the gateway code lives on
  the ASUS. Treat the ASUS checkout as the authoritative origin when
  offline; sync to GitHub when online.

### G-5 — Google Drive as archive/backup
- Dependency: the GPT record archive and the .bak move target (Drive) need
  Google.
- Local replacement (policy): local disk is the primary; the Fabric Evidence
  Ledger on the ASUS is the record of what was built and proven; Drive is a
  backup, never the only copy. The .bak stays local until the upload runs.

### G-6 — The LAN itself runs on wifi, and DHCP addresses drift
- Dependency: ASUS 192.168.1.8 and Pixel 192.168.1.75 talk over the wifi LAN;
  the Pixel's address has drifted (.48 -> .74 -> .75) and hb2_peer repairs it
  each time. "No longer reliant on wifi" means device-to-device links must
  survive without the wifi access point.
- Local replacement/fallback (designed, NOT built): USB ADB for the Pixel
  (platform-tools are on the ASUS; the Pixel supports ADB over USB),
  Ethernet for the ASUS, and static DHCP reservations or a local hosts file
  so addresses stop drifting. A dedicated offline access point or direct
  device-to-device link is the longer-term option.
- Next step: verify the USB ADB path to the Pixel and record static
  addresses for the fleet.

### G-7 — No local model operator is running
- Dependency: local-models-01 is registered with status `unknown`. The
  offline reasoning fallback does not exist yet as a live operator.
- Local replacement (designed, NOT built): an ollama-backed operator process
  on the ASUS that registers, heartbeats, and serves review/classification
  work through the Fabric.
- Next step: build the ollama-backed operator (smallest useful slice: a
  heartbeat + a review endpoint backed by a local model).

### G-8 — Tailscale is cloud-coordinated
- Dependency: Tailscale join/approval goes through login.tailscale.com.
- Local replacement (policy): LAN addressing plus mDNS/static IPs. Tailscale
  is convenience, not core. Not joined anyway (pending Adam's approval); no
  action.

### G-9 — Cloud identity for sign-ins (Google, OAuth)
- Dependency: fresh Google/OAuth sign-ins need the internet.
- Local replacement (by design): the Fabric never requires a fresh cloud
  sign-in for core operation. Operator registration is local; the gateway
  token lives in the ASUS user environment; RDC pairing persists locally.
  Existing sessions keep working offline; only NEW sign-ins need the net.

## What this build does NOT claim

- The Fabric does not make ChatGPT itself work offline. It makes the
  infrastructure keep working offline, and gives ChatGPT's work a local home
  (registry, ledger, handovers) so nothing is trapped in a chat session.
- The RDC relay (G-1) and the wifi LAN (G-6) are the two gaps that would
  actually stop Brogan operating the fleet offline today. Everything else
  degrades to a local equivalent or is already local.
- No gap in this register has been silently kept. Each one names its local
  replacement or fallback, and whether it is built yet.
