"""ZERO_SPEND offline FieldOS <-> AutoCERALYNX candidate contract lane.

Only constructs candidate data and verifies schema boundaries. NO device actions,
model invocation, grant verification, credentials, or Android deployment.
Canonical AutoCERALYNX is in apps/autoceralynx in kernel-plus-server.
"""
from __future__ import annotations
from copy import deepcopy
from datetime import datetime, timezone
import hashlib
import json
import re
from pathlib import Path

SCHEMA = "kernel.autoceralynx.intent/v1"
WORKFLOW = "kernel.fieldos.workflow/v1"
REGISTRY_SOURCE = "0g9769/kernel-plus-server/apps/autoceralynx/registry/capabilities-v1.json"
REGISTRY_PATH = Path(__file__).resolve().parent / "autoceralynx-capabilities.v1.source.json"
REGISTRY_BYTES = REGISTRY_PATH.read_bytes()  # fail closed when snapshot is absent
REGISTRY_SHA256 = hashlib.sha256(REGISTRY_BYTES).hexdigest()
REGISTRY = json.loads(REGISTRY_BYTES)
if REGISTRY.get("registry_version") != "autoceralynx.capabilities/v1" or not isinstance(REGISTRY.get("actions"),dict):
    raise ValueError("CANONICAL_CAPABILITY_REGISTRY_INVALID")
# This is a deliberately narrow PROPOSAL policy, not another capability registry.
PROPOSAL_SCOPE = frozenset({"notification.post", "app.launch", "audio.set_media_volume"})
if not PROPOSAL_SCOPE.issubset(REGISTRY["actions"]):
    raise ValueError("PROPOSAL_POLICY_NOT_IN_CANONICAL_REGISTRY")
ALLOWED_ACTIONS = PROPOSAL_SCOPE
IDENT = re.compile(r"^[A-Za-z][A-Za-z0-9_.:-]{0,95}$")
FIELDOS_KEYS = frozenset({"schema","tenant_id","workspace_id","objective_id","principal_id","workflow_ref","idempotency_key","requested_capability"})
ZERO_SPEND = {"cloud_api": False, "billing": False, "model_auto_pull": False, "github_hosted_runner": False}

def identity(value):
    if not isinstance(value,str) or not IDENT.fullmatch(value):
        raise ValueError("INVALID_IDENTIFIER")
    return value

def draft_intent(raw):
    """Schema-only preflight. This function NEVER authorises execution."""
    if not isinstance(raw,dict) or set(raw)!=FIELDOS_KEYS:
        raise ValueError("INTENT_KEYS_INVALID")
    if raw["schema"] != SCHEMA:
        raise ValueError("INTENT_SCHEMA_INVALID")
    for key in FIELDOS_KEYS-{"schema","requested_capability"}:
        identity(raw[key])
    action=raw["requested_capability"]
    if not isinstance(action,str) or action not in ALLOWED_ACTIONS:
        raise ValueError("CAPABILITY_DENIED")
    intent = {k:raw[k] for k in sorted(FIELDOS_KEYS)}
    body=json.dumps(intent,sort_keys=True,separators=(",",":"),ensure_ascii=False).encode()
    return {"schema":"kernel.autoceralynx.draft-intent/v1","intent":intent,
            "intent_sha256":hashlib.sha256(body).hexdigest(),
            "state":"awaiting_permission_verification",
            "execution_permitted":False,
            "requires_verified_signed_grant":True,
            "requires_human_approval":True,
            "permission_boundary":"trusted external policy verifier, not model output"}

def example_intent():
    return {"schema":SCHEMA,"tenant_id":"tenant-demo","workspace_id":"workspace-ops",
            "objective_id":"objective-001","principal_id":"local-operator",
            "workflow_ref":"workflow-inspection-v1","idempotency_key":"demo-intent-001",
            "requested_capability":"notification.post"}

def make_contract():
    return {
      "schema":"kernel.fieldos.autoceralynx.contract/v1",
      "source_apps":["KERNEL FieldOS","AutoCERALYNX"],
      "intent_schema":SCHEMA,"fieldos_workflow_schema":WORKFLOW,
      "allowed_actions":sorted(ALLOWED_ACTIONS),
      "canonical_registry_source":REGISTRY_SOURCE,
      "canonical_registry_sha256":REGISTRY_SHA256,
      "canonical_registry_version":REGISTRY["registry_version"],
      "registry_actions_count":len(REGISTRY["actions"]),
      "required_intent_keys":sorted(FIELDOS_KEYS),
      "forbidden_user_claims":["approved","grant_verified","run_shell","root","device_owner"],
      "zero_spend":ZERO_SPEND,
      "execution_admission":"DENY_BY_DEFAULT",
      "trusted_grant_verification":"NOT_IMPLEMENTED",
      "current_stage":"isolated_candidate_not_merged_or_deployed",
      "canonical_autoceralynx_source":"apps/autoceralynx/android/",
      "example":draft_intent(example_intent()),
    }

def make_denials():
    cases = {
      "shell_action":dict(example_intent(),requested_capability="shell.exec"),
      "root_action":dict(example_intent(),requested_capability="root.exec"),
      "tenant_missing":{k:v for k,v in example_intent().items() if k!="tenant_id"},
      "claim_approved":dict(example_intent(),approved=True),
      "wrong_schema":dict(example_intent(),schema="kernel.bad/v1"),
      "cross_tenant_reference":dict(example_intent(),tenant_id="../another-tenant"),
      "invalid_idempotency":dict(example_intent(),idempotency_key=""),
    }
    rejected=[]
    for name,case in cases.items():
        try: draft_intent(case)
        except ValueError as exc: rejected.append({"case":name,"denied":True,"reason":str(exc)})
        else: raise AssertionError("SECURITY_NEGATIVE_CASE_NOT_REJECTED:"+name)
    return {"schema":"kernel.autoceralynx.negative-fixtures/v1","denials":rejected,
            "all_denied":len(rejected)==len(cases),"execution_permitted":False,
            "authentication_tested":False}

def make_recovery():
    # Record a contract only; no claim that Android's runtime implements this yet.
    graph={"proposed":["awaiting_permission_verification","cancelled"],
      "awaiting_permission_verification":["queued_after_independent_approval","cancelled"],
      "queued_after_independent_approval":["running","cancelled"],
      "running":["verifying","failed","cancelled"],
      "verifying":["completed","failed"],"completed":[],"failed":[],"cancelled":[]}
    assert all(dest in graph for targets in graph.values() for dest in targets)
    return {"schema":"kernel.autoceralynx.recovery-contract/v1","transitions":graph,
      "idempotency_scope":["tenant_id","principal_id","idempotency_key"],
      "restart_recovery":"requires tested durable lease and signed receipt",
      "live_recovery_verified":False,"status":"contract_candidate_only"}

def make_interop():
    # FieldOS workflow definition maps to a PROPOSAL, never an executable command.
    item=draft_intent(example_intent())
    return {"schema":"kernel.fieldos.autoceralynx.interop/v1",
      "fieldos_input":WORKFLOW,"autoceralynx_output":item["schema"],
      "contract_status":"isolated_candidate",
      "mapping":{"tenant_id":"tenant_id","principal_id":"principal_id",
                 "workflow_definition":"workflow_ref","tool":"requested_capability",
                 "idempotency_key":"idempotency_key"},
      "deny_unverified":True,"human_review_before_effect":True,
      "prototype_proposal":item,"device_executed":False,
      "canonical_integration_verified":False}
