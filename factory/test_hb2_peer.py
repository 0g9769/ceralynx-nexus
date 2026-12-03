import tempfile,unittest
from pathlib import Path
from unittest.mock import patch
import hb2_peer as h
CFG="Host pixel9a-tegu\n    HostName 192.168.1.35\n    User u0_a306\n    Port 8022\n"
class PeerRecoveryTests(unittest.TestCase):
 def test_expected_config(self):
  self.assertEqual(h.config_ip(CFG),"192.168.1.35")
 def test_reject_bad_lan_and_alias(self):
  for value in [CFG.replace("192.168.1.35","8.8.8.8"),CFG.replace("pixel9a-tegu","unverified"),"Host pixel9a-tegu\n    Port 8022"]:
   with self.subTest(config=value),self.assertRaises(RuntimeError):h.config_ip(value)
 def test_missing_pin_denies_every_route(self):
  with patch.object(h,"pin_is_present",return_value=False):
   with self.assertRaisesRegex(RuntimeError,"PINNED"):h.discover(CFG,check=lambda _:True)
 def test_live_healthy_no_scan(self):
  with patch.object(h,"pin_is_present",return_value=True):
   x=h.discover(CFG,check=lambda a:a=="192.168.1.35",inventory=lambda _:self.fail("scanned healthy host"))
  self.assertEqual(x["status"],"HEALTHY")
 def test_readdress_unique_trusted_peer(self):
  with patch.object(h,"pin_is_present",return_value=True):
   result=h.discover(CFG,check=lambda a:a=="192.168.1.37",
       inventory=lambda _:["192.168.1.35","192.168.1.36","192.168.1.37"])
  self.assertEqual(result["address"],"192.168.1.37")
  self.assertFalse(result["changed"])
 def test_no_unique_trust_blocks(self):
  with patch.object(h,"pin_is_present",return_value=True):
   for checked in [set(),{"192.168.1.36","192.168.1.37"}]:
    with self.subTest(matches=checked):
     x=h.discover(CFG,check=lambda a:a in checked,
       inventory=lambda _:["192.168.1.35","192.168.1.36","192.168.1.37"])
     self.assertEqual(x["status"],"BLOCKED_NO_UNIQUE_TRUSTED_HOST")
 def test_dry_run_does_not_edit(self):
  with tempfile.TemporaryDirectory() as d:
   cfg=Path(d)/"config";cfg.write_text(CFG)
   with patch.object(h,"CFG",cfg),patch.object(h,"pin_is_present",return_value=True),patch.object(h,"authenticated",side_effect=lambda a:a.endswith(".37")),patch.object(h,"neighbors",return_value=["192.168.1.37"]):
    out=h.repair()
   self.assertEqual(out["status"],"READDRESS_READY")
   self.assertEqual(cfg.read_text(),CFG)
 def test_apply_backups_and_pins(self):
  with tempfile.TemporaryDirectory() as d:
   cfg=Path(d)/"config";cfg.write_text(CFG)
   with patch.object(h,"CFG",cfg),patch.object(h,"pin_is_present",return_value=True),patch.object(h,"authenticated",side_effect=lambda a:a.endswith(".37")),patch.object(h,"neighbors",return_value=["192.168.1.37"]):
    out=h.repair(dry_run=False)
   self.assertEqual(out["status"],"REPAIRED")
   self.assertIn("HostName 192.168.1.37",cfg.read_text())
   self.assertEqual(Path(out["rollback_backup"]).read_text(),CFG)
 def test_non_lan_authentication_skips_ssh(self):
  with patch.object(h,"checked",side_effect=AssertionError("ssh unexpectedly invoked")):
   self.assertFalse(h.authenticated("8.8.8.8"))
 def test_ssh_command_hardens_hostkey(self):
  observed=[]
  class Response:
   returncode=0
   stdout="HB2_PEER_IDENTITY_OK"
  def fake(cmd,timeout=8):
   observed.extend(cmd);return Response()
  with patch.object(h,"checked",side_effect=fake):
   self.assertTrue(h.authenticated("192.168.1.37"))
  self.assertIn("StrictHostKeyChecking=yes",observed)
  self.assertIn("HostKeyAlias="+h.PIN,observed)
  self.assertIn("BatchMode=yes",observed)
if __name__=="__main__":unittest.main()
