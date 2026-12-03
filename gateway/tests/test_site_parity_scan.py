"""Source-review scanner security and determinism tests."""
from __future__ import annotations
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from site_parity_scan import MAX_INPUT, SCHEMA, main, scan_source

SOURCE = b'''<!doctype html><html><head><title>Site Test</title></head><body><h1>Welcome</h1>
<button aria-label="Export">Save</button><a href="#view">View</a><input type="password" name="credential"/>
<script>localStorage.setItem('x',1); document.addEventListener('click', () => {}); fetch('/api/data');</script>
</body></html>'''

class SourceScannerTests(unittest.TestCase):
    def scan(self, blob=SOURCE):
        return scan_source(blob, source_id='site-test', filename='test.html')

    def test_schema_zero_spend_static(self):
        x=self.scan(); self.assertEqual(x['schema'],SCHEMA)
        self.assertEqual(x['mode'],'static-read-only')
        self.assertEqual(x['policy'],'ZERO_SPEND')
    def test_deterministic_manifest(self):
        self.assertEqual(self.scan(),self.scan())
    def test_byte_hash_grounded(self):
        import hashlib
        self.assertEqual(self.scan()['sourceSha256'],hashlib.sha256(SOURCE).hexdigest())
    def test_no_runtime_or_retirement_claims(self):
        x=self.scan()['assurance']; self.assertFalse(x['runtimeTested'])
        self.assertFalse(x['ownerApprovedRetirement']);self.assertEqual(x['authority'],'NONE')
    def test_ui_evidence_has_location(self):
        x=self.scan(); self.assertEqual(x['counts']['interactiveElements'],3)
        self.assertTrue(all(a['line']>0 and a['column']>=0 for a in x['uiEvidence']))
    def test_code_signals_are_static_only(self):
        x=self.scan(); self.assertIn('network-request',[z['signal'] for z in x['codeSignals']])
        self.assertTrue(all(z['evidenceLevel']=='static-text-only' for z in x['codeSignals']))
    def test_sensitive_text_not_printed(self):
        x=self.scan(b'<button title="Bearer secret-here">Save</button>')
        self.assertNotIn('secret-here',json.dumps(x))
    def test_source_size_bound(self):
        with self.assertRaises(ValueError):self.scan(b'a'*(MAX_INPUT+1))
        with self.assertRaises(ValueError):self.scan(b'')
    def test_unsafe_identity_rejected(self):
        with self.assertRaises(ValueError):scan_source(SOURCE,source_id='../../../tmp',filename='a.html')
        with self.assertRaises(ValueError):scan_source(SOURCE,source_id='ok-id',filename='../../a.html')
    def test_no_network_or_code_execution(self):
        x=self.scan(b'<script>alert("hi")</script><form><button>Approve</button></form>')
        self.assertFalse(x['assurance']['runtimeTested']);self.assertEqual(x['counts']['byTag']['form'],1)
    def test_cli_writes_separate_manifest(self):
        with tempfile.TemporaryDirectory() as td:
            source=Path(td)/'site.html';out=Path(td)/'report.json'
            source.write_bytes(SOURCE)
            self.assertEqual(main([str(source),'--source-id','test-site','--output',str(out)]),0)
            self.assertEqual(json.loads(out.read_text())['sourceId'],'test-site')
            self.assertEqual(source.read_bytes(),SOURCE)
    def test_cli_refuses_source_overwrite(self):
        with tempfile.TemporaryDirectory() as td:
            source=Path(td)/'site.html';source.write_bytes(SOURCE)
            with self.assertRaises(ValueError):main([str(source),'--source-id','test-site','--output',str(source)])

if __name__ == '__main__': unittest.main()