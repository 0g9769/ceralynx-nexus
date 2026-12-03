"""Check that every URL needed by the origin-isolated Android WebView is bundled.

No paid SDK, Android emulator, or device is required to run this source-contract gate.
A passing static contract does NOT prove physical device compatibility.
"""
from __future__ import annotations
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ASSETS = ROOT / 'android/app/src/main/assets'
ACTIVITY = ROOT / 'android/app/src/main/java/com/ceralynx/kernel/nexus/MainActivity.kt'

class AndroidAssetContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.native = ACTIVITY.read_text(encoding='utf-8')
        cls.html = (ASSETS/'index.html').read_text(encoding='utf-8')
        block = re.search(r'private val allowedFiles = setOf\((.*?)\)',cls.native,re.S)
        if not block: raise AssertionError('Android WebView asset whitelist missing')
        cls.allowed = set(re.findall(r'"([a-zA-Z0-9./_-]+)"',block.group(1)))

    def test_every_declared_script_asset_is_whitelisted_and_exists(self):
        names = re.findall(r'<script[^>]+src="\./([^"]+)"',self.html)
        self.assertGreaterEqual(len(names),3)
        for name in names:
            with self.subTest(name=name):
                self.assertIn(name,self.allowed)
                self.assertTrue((ASSETS/name).is_file())

    def test_html_css_icon_manifest_exist_in_saf_origin(self):
        self.assertIn('index.html',self.allowed)
        for name in re.findall(r'(?:href|src)="\./([a-zA-Z0-9./_-]+)"',self.html):
            with self.subTest(name=name):
                self.assertIn(name,self.allowed)
                self.assertTrue((ASSETS/name).is_file())

    def test_parity_module_byte_identical_in_web_and_android(self):
        name='assets/site_parity.js'
        self.assertIn(name,self.allowed)
        self.assertEqual((ROOT/name).read_bytes(),(ASSETS/name).read_bytes())

    def test_android_uses_explicit_saf_export_bridge(self):
        js=(ROOT/'assets/site_parity.js').read_text(encoding='utf-8')
        self.assertIn('scope.NexusNative?.exportJson',js)
        self.assertIn('Intent.ACTION_CREATE_DOCUMENT',self.native)
        self.assertIn('Intent.ACTION_OPEN_DOCUMENT',self.native)

    def test_internet_permission_is_constrained_to_authenticated_local_observer(self):
        # INTERNET was previously forbidden; an intentional new local observer
        # capability must now satisfy a stronger explicit permission boundary.
        import xml.etree.ElementTree as ET
        ns='{http://schemas.android.com/apk/res/android}'
        manifest=ET.parse(ROOT/'android/app/src/main/AndroidManifest.xml').getroot()
        permissions={node.get(ns+'name') for node in manifest.findall('uses-permission')}
        self.assertEqual(permissions, {'android.permission.INTERNET'})
        application=manifest.find('application')
        self.assertEqual(application.get(ns+'networkSecurityConfig'),'@xml/nexus_loopback_network_security')
        self.assertEqual(application.get(ns+'usesCleartextTraffic'),'false')
        xml=ET.parse(ROOT/'android/app/src/main/res/xml/nexus_loopback_network_security.xml').getroot()
        self.assertEqual(xml.find('base-config').get('cleartextTrafficPermitted'),'false')
        scoped=xml.findall('domain-config')
        self.assertEqual(len(scoped),1)
        self.assertEqual({item.text for item in scoped[0].findall('domain')}, {'127.0.0.1','localhost'})
        self.assertIn('Proxy.NO_PROXY',self.native)
        self.assertIn('path !in permittedNativeReads',self.native)
        self.assertIn('connection.requestMethod = "GET"',self.native)

if __name__ == '__main__':unittest.main()