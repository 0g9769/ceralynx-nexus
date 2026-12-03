"""Isolated FieldOS + AutoCERALYNX ZERO_SPEND candidate contract tests."""
import copy
import json
import unittest
from autoceralynx_lane import (
    ALLOWED_ACTIONS,FIELDOS_KEYS,SCHEMA,WORKFLOW,draft_intent,example_intent,
    make_contract,make_denials,make_recovery,make_interop,
)
class JointContractSecurity(unittest.TestCase):
 def test_intent_is_not_executable(self):
  d=draft_intent(example_intent())
  self.assertFalse(d["execution_permitted"])
  self.assertTrue(d["requires_human_approval"])
  self.assertTrue(d["requires_verified_signed_grant"])
  self.assertEqual(d["state"],"awaiting_permission_verification")
 def test_hash_is_deterministic(self):
  a=example_intent(); b=dict(reversed(list(a.items())))
  self.assertEqual(draft_intent(a)["intent_sha256"],draft_intent(b)["intent_sha256"])
 def test_forbidden_action_denied(self):
  for cap in ["shell.exec","root.exec","file.delete","android.adb","system.disable","http.post","notification.listener"]:
   with self.subTest(cap=cap),self.assertRaises(ValueError):draft_intent(dict(example_intent(),requested_capability=cap))
 def test_prompt_injection_unrecognised_fields_denied(self):
  for key in ["approved","grant_verified","tool_args","admin","ignore_previous_instructions"]:
   with self.subTest(key=key),self.assertRaises(ValueError):draft_intent(dict(example_intent(),**{key:True}))
 def test_tenant_and_principal_required(self):
  for field in FIELDOS_KEYS-{"schema","requested_capability"}:
   data=example_intent();del data[field]
   with self.subTest(field=field),self.assertRaises(ValueError):draft_intent(data)
 def test_unsafe_ids_denied(self):
  for bad in ["", "../tenant", "space separated","x"*120,"$TENANT"]:
   with self.subTest(bad=bad),self.assertRaises(ValueError):draft_intent(dict(example_intent(),tenant_id=bad))
 def test_declared_contract_fail_closed(self):
  c=make_contract()
  self.assertEqual(c["execution_admission"],"DENY_BY_DEFAULT")
  self.assertEqual(c["trusted_grant_verification"],"NOT_IMPLEMENTED")
  self.assertFalse(any(c["zero_spend"].values()))
  self.assertEqual(c["intent_schema"],SCHEMA)
  self.assertEqual(c["fieldos_workflow_schema"],WORKFLOW)
 def test_seven_negative_fixtures(self):
  x=make_denials()
  self.assertTrue(x["all_denied"])
  self.assertEqual(len(x["denials"]),7)
  self.assertFalse(x["authentication_tested"])
 def test_recovery_contract_has_no_unapproved_shortcut(self):
  graph=make_recovery()["transitions"]
  self.assertEqual(graph["proposed"],["awaiting_permission_verification","cancelled"])
  self.assertNotIn("running",graph["awaiting_permission_verification"])
  self.assertEqual(graph["completed"],[])
 def test_joint_interop_does_not_execute(self):
  x=make_interop()
  self.assertTrue(x["deny_unverified"])
  self.assertFalse(x["device_executed"])
  self.assertFalse(x["canonical_integration_verified"])
  self.assertEqual(x["autoceralynx_output"],"kernel.autoceralynx.draft-intent/v1")
 def test_canonical_json_roundtrip(self):
  for x in [make_contract(),make_denials(),make_recovery(),make_interop()]:
   self.assertEqual(json.loads(json.dumps(x)),x)
 def test_known_action_still_needs_grant(self):
  for cap in ALLOWED_ACTIONS:
   with self.subTest(cap=cap):
    x=draft_intent(dict(example_intent(),requested_capability=cap))
    self.assertFalse(x["execution_permitted"])
if __name__=="__main__":unittest.main()
