# Nexus v1 demo script

Local-only demo on the operator host (ASUS). No job is dispatched to any
remote machine, no tender system is involved, and nothing leaves the host.

## 1. Resting state

```powershell
$h = @{ Authorization = "Bearer $env:KERNEL_NEXUS_TOKEN" }
Invoke-RestMethod http://127.0.0.1:8768/api/v1/health -Headers $h
```

Expected: `status: local-ready`, `dispatchAuthorized: false`,
`dispatch.blockers: ["NO_READY_JOB"]`, `eligibleWorkers: 1`.

## 2. Make one job dispatchable (operator action, named job only)

Requeue a single ACCEPTED job to READY via the factory dispatcher
(operator-invoked; there is no automatic requeue):

```powershell
python factory/dispatcher.py requeue g3-workflow-packs
```

Health now flips to `dispatchAuthorized: true` with empty blockers.

## 3. Dispatch, execute, receipt

```powershell
# Operator dispatch (most-available-memory worker, 1800s lease):
Invoke-RestMethod -Method Post `
  http://127.0.0.1:8768/api/v1/jobs/g3-workflow-packs/dispatch -Headers $h

# The worker loop claims it on its next cycle (<= 900s), executes it,
# and the receipt forwarder posts the outcome back. Verify:
Invoke-RestMethod http://127.0.0.1:8768/api/v1/jobs -Headers $h
Invoke-RestMethod http://127.0.0.1:8768/api/v1/events -Headers $h
# Expect: job ACCEPTED with a new result_sha, and dispatched + receipt
# events in the hash-chained audit log with integrity PASS.
```

## 4. Negative checks (prove fail-closed)

- Wrong bearer → `401`. Re-dispatch of the same job → `409`.
- Receipt from a non-owner → `409`. Receipt with a wrong
  `result_sha` → `409`. Workspace PUT with forged
  `dispatchAuthorized: true` → `422`.

## 5. Back to rest

After the receipt lands, health returns to `dispatchAuthorized: false`
with blockers `["NO_READY_JOB"]`. That is the normal resting state.

---

## Note on tenders (demo use-case only)

Nexus is infrastructure dispatch — it contains no tender code and never
will. But the *capability it demonstrates* — offline, fail-closed,
auditable workflow execution on local hardware — is the kind of thing
that can be **shown** when talking to a manufacturing/automation
prospect. Example: the Royal Australian Mint RFQ F261640 (AusTender,
"Manufacturing data collection and process control platform", closes
8 Jan 2027) asks for a platform to monitor equipment, collect and
contextualise production data, and automate manufacturing workflows.
A Nexus demo (health → dispatch → receipt, all local, all audited)
is a concrete way to show that pattern working — as a demo only.
Whether the Mint accepts on-premises/offline deployment is still an
open question for that RFQ; nothing in this repo answers it, and no
tender response is drafted here.
