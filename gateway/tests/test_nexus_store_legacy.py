import copy
import json
import tempfile
import unittest
from datetime import datetime, timezone, timedelta
from pathlib import Path
from nexus_store import canonical, digest, export_latest, ingest, open_db, read_snapshot, validate, verify, MAX_BYTES

ROOT=Path(__file__).resolve().parents[1]
SAMPLE=json.loads((ROOT/'assets/snapshot-20261118.json').read_text())

class StoreTests(unittest.TestCase):
 def setUp(self):
  self.temp=tempfile.TemporaryDirectory()
  self.db=open_db(Path(self.temp.name)/'source.db')
 def tearDown(self):
  self.db.close()
  self.temp.cleanup()
 def sample(self): return copy.deepcopy(SAMPLE)
 def test_grounded_snapshot_is_valid(self): self.assertEqual(20,len(validate(self.sample())['observations']))
 def test_deterministic_hash(self):
  a=self.sample();b=dict(reversed(list(a.items())))
  self.assertEqual(digest(canonical(a)), digest(canonical(b)))
 def test_insert_and_export(self):
  self.assertEqual('inserted',ingest(self.db,self.sample())[0]);self.assertEqual(SAMPLE['id'],export_latest(self.db)['id'])
 def test_idempotent(self):
  ingest(self.db,self.sample());self.assertEqual('unchanged',ingest(self.db,self.sample())[0]);self.assertEqual(1,verify(self.db)['events'])
 def test_conflicting_snapshot_id(self):
  ingest(self.db,self.sample()); other=self.sample();other['notes'].append('tampered')
  with self.assertRaisesRegex(ValueError,'conflicting'):ingest(self.db,other)
 def test_future_snapshot_is_rejected(self):
  obj=self.sample();obj['collectedAt']=(datetime.now(timezone.utc)+timedelta(days=2)).isoformat()
  with self.assertRaisesRegex(ValueError,'Future'):validate(obj)
 def test_duplicate_source_is_rejected(self):
  obj=self.sample();obj['sources'].append(copy.deepcopy(obj['sources'][0]))
  with self.assertRaisesRegex(ValueError,'Duplicate source'):validate(obj)
 def test_duplicate_observation_is_rejected(self):
  obj=self.sample();obj['observations'].append(copy.deepcopy(obj['observations'][0]))
  with self.assertRaisesRegex(ValueError,'Duplicate observation'):validate(obj)
 def test_no_verification_escalation(self):
  obj=self.sample();obj['observations'][0]['verification']='independently-verified'
  with self.assertRaisesRegex(ValueError,'unverified'):validate(obj)
 def test_no_insecure_or_credentialed_urls(self):
  for url in ['http://insecure.example/path','https://user:pass@example.com/','javascript:alert(1)']:
   obj=self.sample();obj['sources'][0]['url']=url
   with self.assertRaises(ValueError):validate(obj)
 def test_unknown_source(self):
  obj=self.sample();obj['observations'][0]['source']='fabricated'
  with self.assertRaisesRegex(ValueError,'Unknown'):validate(obj)
 def test_oversize_file(self):
  p=Path(self.temp.name)/'oversized.json';p.write_bytes(b'x'*(MAX_BYTES+1))
  with self.assertRaisesRegex(ValueError,'512 KiB'):read_snapshot(p)
 def test_detect_event_tampering(self):
  ingest(self.db,self.sample());self.db.execute("UPDATE events SET prev_sha256='invalid' WHERE sequence=1");self.db.commit()
  with self.assertRaisesRegex(ValueError,'Event chain'):verify(self.db)
 def test_detect_snapshot_tampering(self):
  ingest(self.db,self.sample());self.db.execute("UPDATE snapshots SET raw_json='{}'");self.db.commit()
  with self.assertRaisesRegex(ValueError,'payload altered'):verify(self.db)
 def test_observations_cannot_change_job_state(self):
  ingest(self.db,self.sample());self.assertNotIn('jobs',export_latest(self.db));self.assertFalse(verify(self.db)['independentVerification'])

if __name__=='__main__': unittest.main(verbosity=2)
