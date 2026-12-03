"""Registry-pinned two-app queue tests. No external side effects."""
import hashlib
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import dispatcher as d
from autoceralynx_lane import (
 REGISTRY, REGISTRY_BYTES, REGISTRY_SHA256, REGISTRY_SOURCE,
 ALLOWED_ACTIONS, make_contract,make_interop
)
class CanonicalAutoceralynxIntake(unittest.TestCase):
 def test_registry_is_pinned_and_allowlist_subset(self):
  self.assertEqual(REGISTRY["registry_version"],"autoceralynx.capabilities/v1")
  self.assertEqual(hashlib.sha256(REGISTRY_BYTES).hexdigest(),REGISTRY_SHA256)
  self.assertEqual(REGISTRY_SOURCE,"0g9769/kernel-plus-server/apps/autoceralynx/registry/capabilities-v1.json")
  self.assertEqual(len(REGISTRY["actions"]),25)
  self.assertTrue(ALLOWED_ACTIONS.issubset(set(REGISTRY["actions"])))
 def test_output_includes_source_provenance_and_no_runtime_claims(self):
  c=make_contract()
  self.assertEqual(c["canonical_registry_sha256"],REGISTRY_SHA256)
  self.assertFalse(make_interop()["canonical_integration_verified"])
  self.assertEqual(c["trusted_grant_verification"],"NOT_IMPLEMENTED")
 def test_new_jobs_are_dependency_gated(self):
  ids={"ac-canonical-registry-20261118","ac-intent-registry-v2","ac-negative-registry-v2","joint-fieldos-auto-registry-v2"}
  # Include the prerequisite G6 contract as already accepted; do not execute it.
  ids.add("g6-connector-contract")
  queue=tuple(j for j in d.QUEUE if j[0] in ids)
  with tempfile.TemporaryDirectory() as tmp,patch.object(d,"QUEUE",queue):
   c=d.connect(Path(tmp)/"joint.db")
   try:
    d.seed(c)
    c.execute("UPDATE commercial_jobs SET status='ACCEPTED' WHERE job_id='g6-connector-contract'")
    first=d.claim(c,"owner1",now=1000)
    self.assertEqual(first["job_id"],"ac-canonical-registry-20261118")
    self.assertIsNone(d.claim(c,"owner2",now=1001))
    c.execute("UPDATE commercial_jobs SET status='ACCEPTED' WHERE job_id=?",(first["job_id"],))
    second=d.claim(c,"owner2",now=1002)
    self.assertEqual(second["job_id"],"ac-intent-registry-v2")
    self.assertIsNone(d.claim(c,"owner3",now=1003))
   finally:c.close()
 def test_idle_queue_admission_skips_redundant_qa(self):
  with tempfile.TemporaryDirectory() as tmp:
   c=d.connect(Path(tmp)/"idle.db")
   try:
    d.seed(c)
    c.execute("UPDATE commercial_jobs SET status='ACCEPTED'")
    self.assertEqual(d.pending_claims(c,now=1000),0)
    c.execute("UPDATE commercial_jobs SET status='READY' WHERE job_id='ac-intent-contract'")
    self.assertEqual(d.pending_claims(c,now=1000),1)
    c.execute("UPDATE commercial_jobs SET status='RUNNING',lease_until=1200 WHERE job_id='ac-intent-contract'")
    self.assertEqual(d.pending_claims(c,now=1100),0)
    self.assertEqual(d.pending_claims(c,now=1200),1)
   finally:c.close()
if __name__=="__main__":unittest.main()
