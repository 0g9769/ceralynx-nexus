"""Contract checks for the Android Nexus native local-only observer bridge.

These are structural source gates, NOT evidence of APK compilation or device QA.
"""
from pathlib import Path
import re
import unittest
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
ANDROID = ROOT / "android/app/src/main"
MANIFEST = ANDROID / "AndroidManifest.xml"
SECURITY = ANDROID / "res/xml/nexus_loopback_network_security.xml"
KOTLIN = ANDROID / "java/com/ceralynx/kernel/nexus/MainActivity.kt"
BROWSER = ROOT / "assets/app.js"
MIRROR = ANDROID / "assets/assets/app.js"
ANDROID_NS = "{http://schemas.android.com/apk/res/android}"

ROUTES = {
    "/api/v1/health",
    "/api/v1/workspace",
    "/api/v1/runtime-observation",
    "/api/v1/logical-fleet-observation",
    "/api/v1/unification",
}


class AndroidLocalObserverContractTests(unittest.TestCase):
    def test_manifest_permissions_are_minimal_and_scoped(self):
        doc = ET.parse(MANIFEST).getroot()
        permissions = {
            element.get(ANDROID_NS + "name")
            for element in doc.findall("uses-permission")
        }
        self.assertEqual(permissions, {"android.permission.INTERNET"})
        app = doc.find("application")
        self.assertEqual(app.get(ANDROID_NS + "usesCleartextTraffic"), "false")
        self.assertEqual(app.get(ANDROID_NS + "networkSecurityConfig"),
                         "@xml/nexus_loopback_network_security")
        self.assertEqual(app.get(ANDROID_NS + "allowBackup"), "false")

    def test_network_security_permits_only_literal_loopback(self):
        doc = ET.parse(SECURITY).getroot()
        self.assertEqual(doc.find("base-config").get("cleartextTrafficPermitted"),"false")
        groups = doc.findall("domain-config")
        self.assertEqual(len(groups),1)
        self.assertEqual(groups[0].get("cleartextTrafficPermitted"),"true")
        domains = groups[0].findall("domain")
        self.assertEqual({x.text for x in domains},{"127.0.0.1","localhost"})
        self.assertTrue(all(x.get("includeSubdomains")=="false" for x in domains))

    def test_native_and_web_route_allowlists_match(self):
        src = KOTLIN.read_text()
        web = BROWSER.read_text()
        a = src.split("private val permittedNativeReads = setOf(",1)[1].split(")",1)[0]
        b = web.split("const allowed=[",1)[1].split("]",1)[0]
        paths = lambda block: set(re.findall(r"""["'](/api/v1/[^"']+)["']""",block))
        self.assertEqual(paths(a),ROUTES)
        self.assertEqual(paths(b),ROUTES)
        self.assertEqual(src.count('private val localGateway = "http://127.0.0.1:29768"'),1)

    def test_native_guards_no_redirect_write_or_unbounded_response(self):
        src=KOTLIN.read_text()
        for gate in (
            '@JavascriptInterface\n        fun readLocalGateway',
            'path !in permittedNativeReads',
            'token.length !in 32..256',
            'Proxy.NO_PROXY',
            'connection.requestMethod = "GET"',
            'connection.instanceFollowRedirects = false',
            'connection.setRequestProperty("Authorization", "Bearer " + token)',
            'connection.setRequestProperty("Origin", localGateway)',
            'bounded.size() + count > 512 * 1024',
            'connection.disconnect()',
        ):
            self.assertIn(gate,src)

    def test_webview_has_no_bypass_or_remote_navigation(self):
        src=KOTLIN.read_text()
        for gate in (
            'allowFileAccess = false',
            'allowContentAccess = false',
            'mixedContentMode = WebSettings.MIXED_CONTENT_NEVER_ALLOW',
            'if (request.isForMainFrame && request.hasGesture() && url.scheme == "https")',
            'return rejected(403, "Forbidden")',
        ):
            self.assertIn(gate,src)
        web=BROWSER.read_text()
        self.assertIn("method!=='GET'||body!==null||!allowed.includes(path)",web)
        self.assertIn("Android native gateway is read-only.",web)
        self.assertEqual(BROWSER.read_bytes(), MIRROR.read_bytes())


if __name__ == "__main__":
    unittest.main()
