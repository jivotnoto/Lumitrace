package io.axpert.platform

import android.Manifest
import android.annotation.SuppressLint
import android.app.AlertDialog
import android.app.NotificationChannel
import android.app.NotificationManager
import android.content.Context
import android.graphics.Bitmap
import android.content.Intent
import android.content.pm.PackageManager
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.webkit.JavascriptInterface
import android.webkit.CookieManager
import android.webkit.SslErrorHandler
import android.webkit.ValueCallback
import android.webkit.WebChromeClient
import android.webkit.WebResourceError
import android.webkit.WebResourceRequest
import android.webkit.WebSettings
import android.webkit.WebView
import android.webkit.WebViewClient
import java.security.KeyStore
import java.security.cert.CertificateFactory
import java.security.cert.X509Certificate
import javax.net.ssl.TrustManagerFactory
import javax.net.ssl.X509TrustManager
import android.widget.Button
import android.widget.TextView
import android.widget.Toast
import androidx.activity.result.ActivityResultLauncher
import androidx.activity.result.contract.ActivityResultContracts
import androidx.appcompat.app.AppCompatActivity
import androidx.core.app.ActivityCompat
import androidx.core.app.NotificationCompat
import androidx.core.app.NotificationManagerCompat
import androidx.core.content.ContextCompat
import androidx.webkit.WebSettingsCompat
import androidx.webkit.WebViewFeature

class MainActivity : AppCompatActivity() {
    companion object {
        private const val NOTIFICATION_CHANNEL_ID = "lumitrace_events"
        private const val NOTIFICATION_PERMISSION_REQUEST = 1001
    }

    private lateinit var webView: WebView
    private lateinit var serverStatusText: TextView
    private lateinit var cookieManager: CookieManager
    private var fileUploadCallback: ValueCallback<Array<Uri>>? = null
    private lateinit var fileChooserLauncher: ActivityResultLauncher<Intent>
    private var activeServerUrl: String? = null
    private var autoLoginDone = false
    private var wasBackgrounded = false
    private var lastNotifiedMessage: String? = null

    @SuppressLint("SetJavaScriptEnabled")
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContentView(R.layout.activity_main)

        fileChooserLauncher = registerForActivityResult(ActivityResultContracts.StartActivityForResult()) { result ->
            val resultUri = if (result.resultCode == RESULT_OK) {
                result.data?.let { intent ->
                    intent.clipData?.let { clip ->
                        Array(clip.itemCount) { i -> clip.getItemAt(i).uri }
                    } ?: intent.data?.let { arrayOf(it) }
                }
            } else null
            fileUploadCallback?.onReceiveValue(resultUri ?: emptyArray())
            fileUploadCallback = null
        }

        webView = findViewById(R.id.main_webview)
        serverStatusText = findViewById(R.id.server_status_text)
        cookieManager = CookieManager.getInstance()

        findViewById<Button>(R.id.open_settings_button).setOnClickListener {
            openSettings()
        }
        findViewById<Button>(R.id.clear_session_button).setOnClickListener {
            clearSessionCookies()
        }

        webView.settings.javaScriptEnabled = true
        webView.settings.domStorageEnabled = true
        webView.settings.useWideViewPort = false
        webView.settings.loadWithOverviewMode = false
        webView.settings.builtInZoomControls = true
        webView.settings.displayZoomControls = false
        webView.settings.setSupportZoom(true)
        webView.settings.cacheMode = WebSettings.LOAD_NO_CACHE
        cookieManager.setAcceptCookie(true)
        cookieManager.setAcceptThirdPartyCookies(webView, true)
        webView.addJavascriptInterface(AndroidNotificationBridge(), "AndroidNotifier")
        if (WebViewFeature.isFeatureSupported(WebViewFeature.ALGORITHMIC_DARKENING)) {
            WebSettingsCompat.setAlgorithmicDarkeningAllowed(webView.settings, true)
        }

        ensureNotificationChannel()
        requestNotificationPermissionIfNeeded()

        webView.webViewClient = object : WebViewClient() {
            override fun onPageStarted(view: WebView?, url: String?, favicon: Bitmap?) {
                supportActionBar?.subtitle = url
            }

            override fun onPageFinished(view: WebView?, url: String?) {
                enforceMobileViewport()
                injectNotificationBridgeHooks()
                if (!autoLoginDone) {
                    autoLoginDone = true
                    attemptAutoLogin()
                }
            }

            override fun shouldOverrideUrlLoading(view: WebView?, request: WebResourceRequest?): Boolean = false

            override fun onReceivedError(view: WebView?, request: WebResourceRequest?, error: WebResourceError?) {
                if (request?.isForMainFrame == true) {
                    Toast.makeText(
                        this@MainActivity,
                        error?.description ?: "Unable to load the server.",
                        Toast.LENGTH_LONG,
                    ).show()
                    notifyEvent(
                        title = "Lumitrace connection error",
                        message = error?.description?.toString() ?: "Unable to load the server.",
                        isError = true,
                    )
                    openSettings()
                }
            }

            override fun onReceivedSslError(view: WebView?, handler: SslErrorHandler, error: android.net.http.SslError?) {
                // Try to validate the cert against system + user trust store
                val cert = error?.certificate?.let {
                    try {
                        val encoded = android.net.http.SslCertificate.saveState(it)
                        val certBytes = encoded.getByteArray("x509-certificate") ?: return@let null
                        CertificateFactory.getInstance("X.509")
                            .generateCertificate(certBytes.inputStream()) as X509Certificate
                    } catch (_: Exception) { null }
                }
                if (cert != null) {
                    try {
                        val tmf = TrustManagerFactory.getInstance(TrustManagerFactory.getDefaultAlgorithm())
                        tmf.init(null as KeyStore?)
                        val tm = tmf.trustManagers.filterIsInstance<X509TrustManager>().firstOrNull()
                        tm?.checkServerTrusted(arrayOf(cert), "RSA")
                        handler.proceed()
                        return
                    } catch (_: Exception) { /* not trusted by default store */ }
                }
                AlertDialog.Builder(this@MainActivity)
                    .setTitle("Certificate warning")
                    .setMessage("This server is using a self-signed or private CA certificate. Proceed only if you trust your local inverter server.")
                    .setPositiveButton("Trust once") { _, _ -> handler.proceed() }
                    .setNegativeButton("Cancel") { _, _ -> handler.cancel() }
                    .show()
            }
        }

        webView.webChromeClient = object : WebChromeClient() {
            override fun onShowFileChooser(
                webView: WebView?,
                filePathCallback: ValueCallback<Array<Uri>>?,
                fileChooserParams: FileChooserParams?
            ): Boolean {
                fileUploadCallback?.onReceiveValue(null)
                fileUploadCallback = filePathCallback
                val intent = fileChooserParams?.createIntent() ?: Intent(Intent.ACTION_GET_CONTENT).apply {
                    type = "*/*"
                    addCategory(Intent.CATEGORY_OPENABLE)
                }
                fileChooserLauncher.launch(intent)
                return true
            }
        }

        loadConfiguredServer()
    }

    override fun onResume() {
        super.onResume()
        webView.onResume()
        val serverUrl = loadSavedServerUrl(this)
        if (serverUrl.isNullOrBlank()) {
            openSettings()
        } else {
            if (serverUrl != activeServerUrl) {
                autoLoginDone = false
                loadServer(serverUrl)
            } else if (wasBackgrounded) {
                wasBackgrounded = false
                webView.post { webView.reload() }
            }
        }
    }

    override fun onStop() {
        super.onStop()
        wasBackgrounded = true
        webView.onPause()
    }

    @Deprecated("Deprecated in Java")
    override fun onBackPressed() {
        if (webView.canGoBack()) {
            webView.goBack()
        } else {
            @Suppress("DEPRECATION")
            super.onBackPressed()
        }
    }

    private fun loadConfiguredServer() {
        val serverUrl = loadSavedServerUrl(this)
        if (serverUrl.isNullOrBlank()) {
            openSettings()
            return
        }
        loadServer(serverUrl)
    }

    private fun loadServer(serverUrl: String) {
        activeServerUrl = serverUrl
        serverStatusText.text = "Server: $serverUrl"
        webView.clearCache(true)
        webView.loadUrl(serverUrl)
        LumitraceWidget.requestRefresh(this)
    }

    private fun attemptAutoLogin() {
        val creds = loadSavedCredentials(this) ?: return
        val serverUrl = activeServerUrl ?: return
        val username = creds.first.replace("'", "\\'")
        val password = creds.second.replace("'", "\\'")
        val js = """
            (async function() {
                try {
                    const r = await fetch('/api/v1/users/me', { credentials: 'same-origin' });
                    if (r.ok) {
                        const me = await r.json();
                        if (me.authenticated) return;
                    }
                    const fd = new FormData();
                    fd.append('username', '${username}');
                    fd.append('password', '${password}');
                    const login = await fetch('/api/v1/auth/login', { method: 'POST', body: fd, credentials: 'same-origin' });
                    if (login.ok) location.reload();
                } catch(e) {}
            })();
        """.trimIndent()
        webView.evaluateJavascript(js, null)
    }

    private fun enforceMobileViewport() {
        val js = """
            (function() {
                try {
                    var meta = document.querySelector('meta[name="viewport"]');
                    if (!meta) {
                        meta = document.createElement('meta');
                        meta.setAttribute('name', 'viewport');
                        document.head.appendChild(meta);
                    }
                    meta.setAttribute('content', 'width=device-width, initial-scale=1.0, maximum-scale=1.0, user-scalable=no');
                    document.documentElement.style.overflowX = 'hidden';
                    document.body.style.overflowX = 'hidden';
                    document.body.style.maxWidth = '100vw';
                } catch(e) {}
            })();
        """.trimIndent()
        webView.evaluateJavascript(js, null)
    }

    private fun injectNotificationBridgeHooks() {
        val js = """
            (function() {
                try {
                    if (window.__lumitraceAndroidNotifierInstalled) return;
                    window.__lumitraceAndroidNotifierInstalled = true;

                    function safeNotify(kind, message) {
                        try {
                            if (window.AndroidNotifier && typeof window.AndroidNotifier.notifyEvent === 'function') {
                                window.AndroidNotifier.notifyEvent(String(kind || ''), String(message || ''));
                            }
                        } catch (e) {}
                    }

                    const originalFetch = window.fetch;
                    if (typeof originalFetch === 'function') {
                        window.fetch = async function() {
                            const req = arguments[0];
                            const init = arguments[1] || {};
                            const method = String((init.method || 'GET')).toUpperCase();
                            try {
                                const res = await originalFetch.apply(this, arguments);
                                if (method !== 'GET' && res && res.ok) {
                                    safeNotify('success', 'Setting changed successfully');
                                }
                                if (res && !res.ok) {
                                    safeNotify('error', 'Request failed (' + method + ' ' + res.status + ')');
                                }
                                return res;
                            } catch (err) {
                                safeNotify('error', 'Network error while saving settings');
                                throw err;
                            }
                        };
                    }

                    window.addEventListener('error', function(event) {
                        const msg = (event && event.message) ? event.message : 'Unexpected page error';
                        safeNotify('error', msg);
                    });

                    window.addEventListener('unhandledrejection', function(event) {
                        const reason = event && event.reason ? String(event.reason) : 'Unhandled promise rejection';
                        safeNotify('error', reason);
                    });
                } catch (e) {}
            })();
        """.trimIndent()
        webView.evaluateJavascript(js, null)
    }

    private fun ensureNotificationChannel() {
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.O) return
        val channel = NotificationChannel(
            NOTIFICATION_CHANNEL_ID,
            "Lumitrace Events",
            NotificationManager.IMPORTANCE_DEFAULT,
        ).apply {
            description = "Setting changes and runtime errors from Lumitrace"
        }
        val manager = getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager
        manager.createNotificationChannel(channel)
    }

    private fun requestNotificationPermissionIfNeeded() {
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.TIRAMISU) return
        val granted = ContextCompat.checkSelfPermission(this, Manifest.permission.POST_NOTIFICATIONS) == PackageManager.PERMISSION_GRANTED
        if (!granted) {
            ActivityCompat.requestPermissions(
                this,
                arrayOf(Manifest.permission.POST_NOTIFICATIONS),
                NOTIFICATION_PERMISSION_REQUEST,
            )
        }
    }

    private fun notifyEvent(title: String, message: String, isError: Boolean) {
        val normalized = "${'$'}title|${'$'}message"
        if (normalized == lastNotifiedMessage) return
        lastNotifiedMessage = normalized

        val notification = NotificationCompat.Builder(this, NOTIFICATION_CHANNEL_ID)
            .setSmallIcon(android.R.drawable.stat_notify_sync)
            .setContentTitle(title)
            .setContentText(message)
            .setStyle(NotificationCompat.BigTextStyle().bigText(message))
            .setPriority(if (isError) NotificationCompat.PRIORITY_HIGH else NotificationCompat.PRIORITY_DEFAULT)
            .setAutoCancel(true)
            .build()

        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
            val granted = ContextCompat.checkSelfPermission(this, Manifest.permission.POST_NOTIFICATIONS) == PackageManager.PERMISSION_GRANTED
            if (!granted) return
        }
        NotificationManagerCompat.from(this).notify((System.currentTimeMillis() % Int.MAX_VALUE).toInt(), notification)
    }

    inner class AndroidNotificationBridge {
        @JavascriptInterface
        fun notifyEvent(kind: String, message: String) {
            runOnUiThread {
                val normalizedKind = kind.trim().lowercase()
                val isHighPriority = normalizedKind == "error" || normalizedKind == "battery_low" || normalizedKind == "mode_fault"
                val title = when (normalizedKind) {
                    "battery_low" -> "Battery reserve reached"
                    "battery_full" -> "Battery charged"
                    "battery_charging" -> "Battery charging"
                    "battery_recovered" -> "Battery recovered"
                    "mode_battery" -> "Running on battery"
                    "mode_utility" -> "Returned to utility"
                    "mode_fault" -> "Fault mode detected"
                    "warn" -> "Lumitrace warning"
                    "error" -> "Lumitrace error"
                    else -> "Lumitrace update"
                }
                notifyEvent(title, message.ifBlank { if (normalizedKind == "error") "Unknown error" else "Setting changed" }, isHighPriority)
            }
        }
    }

    private fun clearSessionCookies() {
        autoLoginDone = false
        cookieManager.removeAllCookies { _ ->
            cookieManager.flush()
            webView.clearHistory()
            Toast.makeText(this, "Session cookies cleared", Toast.LENGTH_SHORT).show()
            activeServerUrl?.let { webView.loadUrl(it) }
        }
    }

    private fun openSettings() {
        autoLoginDone = false
        startActivity(Intent(this, SettingsActivity::class.java))
    }
}
