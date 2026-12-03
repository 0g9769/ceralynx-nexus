package com.ceralynx.kernel.nexus

import android.annotation.SuppressLint
import android.app.Activity
import android.content.Intent
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.view.ViewGroup
import android.webkit.JavascriptInterface
import android.webkit.GeolocationPermissions
import android.webkit.PermissionRequest
import android.webkit.WebChromeClient
import android.webkit.WebResourceRequest
import android.webkit.WebResourceResponse
import android.webkit.WebSettings
import android.webkit.WebView
import android.webkit.WebViewClient
import android.widget.FrameLayout
import android.widget.Toast
import org.json.JSONTokener
import java.io.ByteArrayInputStream
import java.io.ByteArrayOutputStream
import java.io.InputStream
import java.net.HttpURLConnection
import java.net.Proxy
import java.net.URL
import org.json.JSONObject

/**
 * ZERO_SPEND local-first hybrid packaging candidate for KERNEL+ Nexus Studio.
 *
 * The virtual HTTPS origin serves only known bundled resources.
 * INTERNET is scoped by a native GET-only allowlist to the owner's fixed
 * loopback Nexus observer; there is no WebView remote navigation, file URL
 * access or background device control. File exports use an Android SAF picker.
 * Production signing, Android 16 edge-to-edge and actual device QA remain gated.
 */
class MainActivity : Activity() {
    private lateinit var webView: WebView
    private var pendingFileChooser: android.webkit.ValueCallback<Array<Uri>>? = null
    private var pendingExport: ByteArray? = null
    private val chooserRequest = 701
    private val exportRequest = 702
    private val origin = "https://appassets.androidplatform.net"
    // Only the locally supervised Nexus observer. No LAN, DNS or arbitrary URL.
    private val localGateway = "http://127.0.0.1:29768"
    private val permittedNativeReads = setOf(
        "/api/v1/health",
        "/api/v1/workspace",
        "/api/v1/runtime-observation",
        "/api/v1/logical-fleet-observation",
        "/api/v1/unification"
    )
    private val allowedFiles = setOf(
        "index.html", "manifest.webmanifest", "sw.js",
        "assets/nexus.css", "assets/app.js", "assets/seed.js", "assets/migration.js", "assets/site_parity.js",
        "assets/icon.svg", "assets/seed.json", "assets/snapshot-20261118.json"
    )

    @SuppressLint("SetJavaScriptEnabled")
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        webView = WebView(this)
        webView.layoutParams = FrameLayout.LayoutParams(
            ViewGroup.LayoutParams.MATCH_PARENT,
            ViewGroup.LayoutParams.MATCH_PARENT
        )
        webView.setBackgroundColor(0xff090d15.toInt())
        webView.settings.apply {
            javaScriptEnabled = true
            domStorageEnabled = true
            allowFileAccess = false
            allowContentAccess = false
            javaScriptCanOpenWindowsAutomatically = false
            setSupportMultipleWindows(false)
            mixedContentMode = WebSettings.MIXED_CONTENT_NEVER_ALLOW
            mediaPlaybackRequiresUserGesture = true
            databaseEnabled = false
            setGeolocationEnabled(false)
        }
        @Suppress("DEPRECATION")
        webView.settings.allowFileAccessFromFileURLs = false
        @Suppress("DEPRECATION")
        webView.settings.allowUniversalAccessFromFileURLs = false
        if (Build.VERSION.SDK_INT >= 26) {
            webView.settings.safeBrowsingEnabled = true
        }
        WebView.setWebContentsDebuggingEnabled(BuildConfigDebug.enabled)
        webView.webViewClient = object : WebViewClient() {
            override fun shouldInterceptRequest(view: WebView, request: WebResourceRequest): WebResourceResponse = serveAsset(request.url)
            override fun shouldOverrideUrlLoading(view: WebView, request: WebResourceRequest): Boolean {
                val url = request.url
                if (url.scheme == "https" && url.host == "appassets.androidplatform.net" &&
                    url.path?.startsWith("/assets/") == true) return false
                // External docs only open in a separate browser after a user click.
                if (request.isForMainFrame && request.hasGesture() && url.scheme == "https") {
                    try { startActivity(Intent(Intent.ACTION_VIEW, url).addCategory(Intent.CATEGORY_BROWSABLE)) }
                    catch (_: Exception) { Toast.makeText(this@MainActivity, "No browser installed", Toast.LENGTH_SHORT).show() }
                }
                return true
            }
            override fun onReceivedSslError(view: WebView, handler: android.webkit.SslErrorHandler, error: android.net.http.SslError) {
                handler.cancel()
            }
        }
        webView.webChromeClient = object : WebChromeClient() {
            override fun onPermissionRequest(request: PermissionRequest) { request.deny() }
            override fun onGeolocationPermissionsShowPrompt(origin: String, callback: GeolocationPermissions.Callback) {
                callback.invoke(origin, false, false)
            }
            override fun onShowFileChooser(view: WebView, callback: android.webkit.ValueCallback<Array<Uri>>, params: FileChooserParams): Boolean {
                pendingFileChooser?.onReceiveValue(null)
                pendingFileChooser = callback
                val intent = Intent(Intent.ACTION_OPEN_DOCUMENT).apply {
                    type = "application/json"
                    addCategory(Intent.CATEGORY_OPENABLE)
                }
                return try { startActivityForResult(intent, chooserRequest); true }
                catch (_: Exception) { pendingFileChooser = null; callback.onReceiveValue(null); false }
            }
        }
        webView.addJavascriptInterface(NexusExport(), "NexusNative")
        setContentView(webView)
        if (savedInstanceState != null) webView.restoreState(savedInstanceState)
        else webView.loadUrl("$origin/assets/index.html")
    }

    private fun serveAsset(uri: Uri): WebResourceResponse {
        val path = uri.path.orEmpty()
        if (uri.scheme != "https" || uri.host != "appassets.androidplatform.net" ||
            !path.startsWith("/assets/")) return rejected(403, "Forbidden")
        val filename = path.removePrefix("/assets/")
        if (filename !in allowedFiles) return rejected(404, "Not Found")
        return try {
            val stream: InputStream = assets.open(filename)
            WebResourceResponse(contentType(filename), "UTF-8", 200, "OK",
                mapOf("Cache-Control" to "no-cache", "X-Content-Type-Options" to "nosniff"), stream)
        } catch (_: Exception) { rejected(404, "Not Found") }
    }

    private fun rejected(code: Int, reason: String): WebResourceResponse =
        WebResourceResponse("text/plain", "UTF-8", code, reason,
            mapOf("Cache-Control" to "no-store"), ByteArrayInputStream(ByteArray(0)))

    private fun contentType(name: String): String = when {
        name.endsWith(".html") -> "text/html"
        name.endsWith(".js") -> "application/javascript"
        name.endsWith(".css") -> "text/css"
        name.endsWith(".json") || name.endsWith(".webmanifest") -> "application/json"
        name.endsWith(".svg") -> "image/svg+xml"
        else -> "application/octet-stream"
    }

    private inner class NexusExport {
        private fun readError(code: Int, message: String): String =
            JSONObject().put("status", code).put(
                "data", JSONObject().put("error", message)
            ).toString()

        /**
         * The only native-network bridge: authenticated, no redirects,
         * literal localhost, exact route allowlist, bounded JSON and GET only.
         * A WebView never receives ambient filesystem, device or command rights.
         */
        @JavascriptInterface
        fun readLocalGateway(path: String?, token: String?): String {
            if (path == null || path !in permittedNativeReads ||
                token.isNullOrBlank() || token.length !in 32..256 ||
                token.any { it.code < 33 || it.code > 126 }) {
                return readError(403, "Native observation grant rejected")
            }
            val connection = try {
                URL(localGateway + path).openConnection(Proxy.NO_PROXY) as HttpURLConnection
            } catch (_: Exception) { return readError(503, "Local Nexus observer unavailable") }
            return try {
                connection.requestMethod = "GET"
                connection.instanceFollowRedirects = false
                connection.connectTimeout = 2500
                connection.readTimeout = 3000
                connection.useCaches = false
                connection.setRequestProperty("Authorization", "Bearer " + token)
                connection.setRequestProperty("Accept", "application/json")
                connection.setRequestProperty("Origin", localGateway)
                val code = connection.responseCode
                if (code in 300..399) return readError(503, "Redirects prohibited")
                val input = if (code in 200..299) connection.inputStream else connection.errorStream
                val bounded = ByteArrayOutputStream()
                input?.use { stream ->
                    val buffer = ByteArray(8192)
                    while (true) {
                        val count = stream.read(buffer)
                        if (count < 0) break
                        if (bounded.size() + count > 512 * 1024) {
                            return readError(503, "Observation exceeded response bound")
                        }
                        bounded.write(buffer, 0, count)
                    }
                }
                val parsed = JSONTokener(bounded.toString("UTF-8")).nextValue()
                if (parsed !is JSONObject) return readError(503, "Malformed observer response")
                JSONObject().put("status", code).put("data", parsed).toString()
            } catch (_: Exception) {
                readError(503, "Authenticated local observer request failed")
            } finally { connection.disconnect() }
        }

        @JavascriptInterface
        fun exportJson(filename: String?, content: String?) {
            if (filename.isNullOrBlank() || content.isNullOrBlank()) return
            if (!filename.matches(Regex("[a-zA-Z0-9_.-]{1,90}\\.json"))) return
            val bytes = content.toByteArray(Charsets.UTF_8)
            if (bytes.size > 2 * 1024 * 1024) return
            try { JSONTokener(content).nextValue() } catch (_: Exception) { return }
            Handler(Looper.getMainLooper()).post {
                if (pendingExport != null) return@post
                pendingExport = bytes
                val intent = Intent(Intent.ACTION_CREATE_DOCUMENT).apply {
                    addCategory(Intent.CATEGORY_OPENABLE)
                    type = "application/json"
                    putExtra(Intent.EXTRA_TITLE, filename)
                }
                try { startActivityForResult(intent, exportRequest) }
                catch (_: Exception) { pendingExport = null }
            }
        }
    }

    @Deprecated("Uses Activity result callbacks for plain Android SDK only; modern AndroidX migration is a later gate.")
    override fun onActivityResult(requestCode: Int, resultCode: Int, data: Intent?) {
        super.onActivityResult(requestCode, resultCode, data)
        if (requestCode == chooserRequest) {
            pendingFileChooser?.onReceiveValue(
                if (resultCode == RESULT_OK && data?.data != null) arrayOf(data.data!!) else null
            )
            pendingFileChooser = null
        }
        if (requestCode == exportRequest) {
            val bytes = pendingExport
            pendingExport = null
            if (resultCode == RESULT_OK && data?.data != null && bytes != null) {
                try {
                    contentResolver.openOutputStream(data.data!!, "w")?.use { it.write(bytes) }
                    Toast.makeText(this, "Evidence export saved", Toast.LENGTH_SHORT).show()
                } catch (_: Exception) {
                    Toast.makeText(this, "Export failed; no data was sent", Toast.LENGTH_SHORT).show()
                }
            }
        }
    }

    override fun onSaveInstanceState(outState: Bundle) {
        webView.saveState(outState)
        super.onSaveInstanceState(outState)
    }

    @Deprecated("Legacy back behavior, to be migrated to predictive back acceptance.")
    override fun onBackPressed() {
        if (webView.canGoBack()) webView.goBack() else super.onBackPressed()
    }

    override fun onDestroy() {
        webView.removeJavascriptInterface("NexusNative")
        webView.destroy()
        super.onDestroy()
    }
}

/** Only debug builds may enable web content debugging, and no remote content is loaded. */
private object BuildConfigDebug { val enabled: Boolean = false }
