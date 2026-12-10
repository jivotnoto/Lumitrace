package io.axpert.platform

import android.Manifest
import android.annotation.SuppressLint
import android.app.NotificationChannel
import android.app.NotificationManager
import android.content.Context
import android.content.res.Configuration
import android.graphics.Bitmap
import android.content.Intent
import android.content.pm.PackageManager
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.view.View
import android.webkit.WebResourceResponse
import android.webkit.RenderProcessGoneDetail
import android.webkit.WebViewRenderProcess
import android.webkit.WebViewRenderProcessClient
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
import androidx.webkit.WebViewCompat
import org.json.JSONObject

class MainActivity : AppCompatActivity() {
    companion object {
        private const val NOTIFICATION_CHANNEL_ID = "lumitrace_events"
        private const val NOTIFICATION_PERMISSION_REQUEST = 1001
        private const val BACKGROUND_RELOAD_THRESHOLD_MS = 60_000L
        private const val STATE_WEBVIEW = "lumitrace.webview_state"
        private const val STATE_ACTIVE_SERVER_URL = "lumitrace.active_server_url"
        private const val STATE_AUTO_LOGIN_DONE = "lumitrace.auto_login_done"
        private const val STATE_BACKGROUNDED_AT = "lumitrace.backgrounded_at"
    }

    private lateinit var webView: WebView
    private lateinit var serverStatusText: TextView
    private lateinit var cookieManager: CookieManager
    private var fileUploadCallback: ValueCallback<Array<Uri>>? = null
    private lateinit var fileChooserLauncher: ActivityResultLauncher<Intent>
    private var activeServerUrl: String? = null
    private var autoLoginDone = false
    private var backgroundedAt: Long = 0L
    private val recentNotifications = linkedMapOf<String, Long>()
    private var bridgeOrigin: String? = null
    private val recoveryHandler = Handler(Looper.getMainLooper())
    private lateinit var connectionStatusText: TextView
    private var failedPage = false
    private var foreground = false
    private var retries = 0
    private var retryUrl: String? = null
    private var rendererGone = false
    private var certificatePending = false
    private var rendererUnresponsive = false
    private var restartRenderer = false
    private val retryLoad = Runnable { if (foreground && failedPage && !certificatePending) refreshPage(false) }
    private val loadTimeout = Runnable {
        if (foreground && !certificatePending) {
            webView.stopLoading()
            showConnectionFailure("The server took too long to respond.")
        }
    }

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
        connectionStatusText = findViewById(R.id.connection_status_text)
        cookieManager = CookieManager.getInstance()
        findViewById<Button>(R.id.refresh_button).setOnClickListener { refreshPage(true) }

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
        webView.settings.cacheMode = WebSettings.LOAD_DEFAULT
        webView.settings.offscreenPreRaster = false
        cookieManager.setAcceptCookie(true)
        cookieManager.setAcceptThirdPartyCookies(webView, false)
        webView.isSaveEnabled = true
        configureNotificationBridge(loadSavedServerUrl(this))
        webView.setWebViewRenderProcessClient(object : WebViewRenderProcessClient() {
            override fun onRenderProcessUnresponsive(view: WebView, renderer: WebViewRenderProcess?) {
                rendererUnresponsive = true
                recoveryHandler.removeCallbacksAndMessages(null)
                connectionStatusText.visibility = View.VISIBLE
                connectionStatusText.text = "The page is not responding. Tap Refresh to restart it. Unsaved edits may be lost."
            }

            override fun onRenderProcessResponsive(view: WebView, renderer: WebViewRenderProcess?) {
                rendererUnresponsive = false
                if (!failedPage) connectionStatusText.visibility = View.GONE
            }
        })
        disableWebViewForcedDarkening()

        ensureNotificationChannel()
        requestNotificationPermissionIfNeeded()

        webView.webViewClient = object : WebViewClient() {
            override fun onPageStarted(view: WebView?, url: String?, favicon: Bitmap?) {
                if (!isServerPage(url)) {
                    view?.stopLoading()
                    showConnectionFailure("Navigation outside the configured server was blocked. Check Server Settings.")
                    return
                }
                supportActionBar?.subtitle = url
                retryUrl = url
                failedPage = false
                connectionStatusText.visibility = View.VISIBLE
                connectionStatusText.text = "Connecting... Tap Refresh if the page stops responding."
                recoveryHandler.removeCallbacks(loadTimeout)
                recoveryHandler.postDelayed(loadTimeout, 25_000L)
            }

            override fun onPageFinished(view: WebView?, url: String?) {
                recoveryHandler.removeCallbacks(loadTimeout)
                if (failedPage || certificatePending || !isServerPage(url)) return
                retries = 0
                recoveryHandler.removeCallbacks(retryLoad)
                connectionStatusText.visibility = View.GONE
                enforceMobileViewport()
                injectNotificationBridgeHooks()
                if (!autoLoginDone) {
                    autoLoginDone = true
                    attemptAutoLogin()
                }
            }

            override fun shouldOverrideUrlLoading(view: WebView?, request: WebResourceRequest?): Boolean {
                if (isServerPage(request?.url?.toString())) return false
                if (request?.isForMainFrame == true && request.hasGesture() &&
                    request.url.scheme in listOf("https", "http")) {
                    runCatching { startActivity(Intent(Intent.ACTION_VIEW, request.url)) }
                }
                return true
            }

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
                    showConnectionFailure(error?.description?.toString() ?: "Unable to reach the server.")
                }
            }

            override fun onReceivedHttpError(view: WebView?, request: WebResourceRequest?, response: WebResourceResponse?) {
                if (request?.isForMainFrame == true) {
                    showConnectionFailure("Server returned HTTP ${response?.statusCode}. Check the server and tap Refresh.")
                }
            }

            override fun onRenderProcessGone(view: WebView?, detail: RenderProcessGoneDetail?): Boolean {
                recoveryHandler.removeCallbacksAndMessages(null)
                rendererGone = true
                (webView.parent as? android.view.ViewGroup)?.removeView(webView)
                webView.destroy()
                connectionStatusText.visibility = View.VISIBLE
                connectionStatusText.text = "The page renderer stopped. Tap Refresh to reopen the dashboard."
                if (restartRenderer) recreate()
                return true
            }

            @SuppressLint("WebViewClientOnReceivedSslError")
            override fun onReceivedSslError(view: WebView?, handler: SslErrorHandler, error: android.net.http.SslError?) {
                certificatePending = true
                recoveryHandler.removeCallbacks(loadTimeout)
                recoveryHandler.removeCallbacks(retryLoad)
                val exactPin = error?.primaryError == android.net.http.SslError.SSL_UNTRUSTED &&
                    isServerPage(error.url) && isPinnedCertificate(this@MainActivity,
                        serverOrigin(error.url), certificateSha256(error.certificate))
                if (exactPin) {
                    handler.proceed()
                    certificatePending = false
                    recoveryHandler.postDelayed(loadTimeout, 25_000L)
                    return
                }
                handler.cancel()
                certificatePending = false
                retries = 3
                showConnectionFailure("HTTPS certificate validation failed. Install your CA in Android's trusted credentials and use the hostname on the certificate. Check its expiry and the server certificate chain.")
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

        if (!restoreSavedWebViewState(savedInstanceState)) {
            loadConfiguredServer()
        }
    }

    override fun onResume() {
        super.onResume()
        foreground = true
        if (rendererGone) return
        webView.onResume()
        val serverUrl = loadSavedServerUrl(this)
        if (serverUrl.isNullOrBlank()) {
            openSettings()
        } else {
            if (serverUrl != activeServerUrl) {
                autoLoginDone = false
                loadServer(serverUrl)
            } else if (failedPage || webView.url.isNullOrBlank()) {
                refreshPage(true)
            } else if (backgroundedAt > 0L && (System.currentTimeMillis() - backgroundedAt) > BACKGROUND_RELOAD_THRESHOLD_MS) {
                backgroundedAt = 0L
                webView.post {
                    if (isServerPage(webView.url)) webView.evaluateJavascript(
                        "window.dispatchEvent(new Event('volmon:resume'));", null)
                }
            } else {
                backgroundedAt = 0L
            }
        }
    }

    override fun onStop() {
        super.onStop()
        foreground = false
        recoveryHandler.removeCallbacksAndMessages(null)
        backgroundedAt = System.currentTimeMillis()
        if (!rendererGone) webView.onPause()
    }

    override fun onDestroy() {
        recoveryHandler.removeCallbacksAndMessages(null)
        fileUploadCallback?.onReceiveValue(null)
        if (!rendererGone) webView.destroy()
        super.onDestroy()
    }

    private fun refreshPage(manual: Boolean) {
        if (rendererGone) { recreate(); return }
        if (rendererUnresponsive) {
            restartRenderer = true
            if (webView.webViewRenderProcess?.terminate() == true) return
            restartRenderer = false
        }
        if (certificatePending) return
        if (manual) retries = 0
        recoveryHandler.removeCallbacksAndMessages(null)
        val target = retryUrl?.takeIf { it.startsWith("https://") || it.startsWith("http://") }
            ?: activeServerUrl ?: loadSavedServerUrl(this)
        if (target.isNullOrBlank()) { openSettings(); return }
        autoLoginDone = false
        webView.stopLoading()
        webView.loadUrl(target)
    }

    private fun showConnectionFailure(message: String) {
        failedPage = true
        recoveryHandler.removeCallbacks(loadTimeout)
        recoveryHandler.removeCallbacks(retryLoad)
        connectionStatusText.visibility = View.VISIBLE
        connectionStatusText.text = "$message Check Wi-Fi/VPN and the server address. Tap Refresh to retry."
        if (foreground && retries < 3 && !certificatePending) {
            retries += 1
            connectionStatusText.append(" Automatic retry $retries/3 pending.")
            recoveryHandler.postDelayed(retryLoad, retries * 5_000L)
        }
    }

    override fun onSaveInstanceState(outState: Bundle) {
        if (rendererGone) { super.onSaveInstanceState(outState); return }
        val webViewState = Bundle()
        webView.saveState(webViewState)
        outState.putBundle(STATE_WEBVIEW, webViewState)
        outState.putString(STATE_ACTIVE_SERVER_URL, activeServerUrl)
        outState.putBoolean(STATE_AUTO_LOGIN_DONE, autoLoginDone)
        outState.putLong(STATE_BACKGROUNDED_AT, backgroundedAt)
        super.onSaveInstanceState(outState)
    }

    override fun onConfigurationChanged(newConfig: Configuration) {
        super.onConfigurationChanged(newConfig)
        if (rendererGone) return
        webView.post {
            enforceMobileViewport()
        }
    }

    @Deprecated("Deprecated in Java")
    override fun onBackPressed() {
        if (!rendererGone && webView.canGoBack()) {
            webView.goBack()
        } else {
            @Suppress("DEPRECATION")
            super.onBackPressed()
        }
    }

    private fun loadConfiguredServer() {
        val serverUrl = loadSavedServerUrl(this)
        if (serverUrl.isNullOrBlank()) {
            updateServerStatus(null)
            openSettings()
            return
        }
        loadServer(serverUrl)
    }

    private fun loadServer(serverUrl: String) {
        retries = 0
        retryUrl = serverUrl
        activeServerUrl = serverUrl
        configureNotificationBridge(serverUrl)
        updateServerStatus(serverUrl)
        webView.loadUrl(serverUrl)
        LumitraceWidget.requestRefresh(this)
    }

    private fun restoreSavedWebViewState(savedInstanceState: Bundle?): Boolean {
        if (savedInstanceState == null) return false
        activeServerUrl = savedInstanceState.getString(STATE_ACTIVE_SERVER_URL) ?: loadSavedServerUrl(this)
        autoLoginDone = savedInstanceState.getBoolean(STATE_AUTO_LOGIN_DONE, false)
        backgroundedAt = savedInstanceState.getLong(STATE_BACKGROUNDED_AT, 0L)
        updateServerStatus(activeServerUrl)

        val webViewState = savedInstanceState.getBundle(STATE_WEBVIEW) ?: return false
        val restoredHistory = webView.restoreState(webViewState) ?: return false
        return restoredHistory.size > 0
    }

    private fun updateServerStatus(serverUrl: String?) {
        serverStatusText.text = if (serverUrl.isNullOrBlank()) {
            "Server: not configured"
        } else {
            "Server: $serverUrl"
        }
    }

    @Suppress("DEPRECATION")
    private fun disableWebViewForcedDarkening() {
        // The web UI owns theme selection. Android/WebView forced darkening can
        // override the dashboard "White" theme on Android 10+ devices.
        if (WebViewFeature.isFeatureSupported(WebViewFeature.ALGORITHMIC_DARKENING)) {
            WebSettingsCompat.setAlgorithmicDarkeningAllowed(webView.settings, false)
        } else if (WebViewFeature.isFeatureSupported(WebViewFeature.FORCE_DARK)) {
            WebSettingsCompat.setForceDark(webView.settings, WebSettingsCompat.FORCE_DARK_OFF)
        }
    }

    private fun attemptAutoLogin() {
        if (!isServerPage(webView.url) || Uri.parse(activeServerUrl ?: return).scheme != "https") return
        val creds = loadSavedCredentials(this) ?: return
        val origin = JSONObject.quote(serverOrigin(activeServerUrl))
        val username = JSONObject.quote(creds.first)
        val password = JSONObject.quote(creds.second)
        val js = """
            (async function() {
                try {
                    if (location.origin !== $origin) return;
                    const r = await fetch('/api/v1/users/me', { credentials: 'same-origin' });
                    if (r.ok) {
                        const me = await r.json();
                        if (me.authenticated) return;
                    }
                    const fd = new FormData();
                    fd.append('username', $username);
                    fd.append('password', $password);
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
                    if (window.AndroidEvents) {
                        window.AndroidNotifier = { notifyEvent: function(kind, message) {
                            window.AndroidEvents.postMessage(JSON.stringify({kind: String(kind), message: String(message)}));
                        }};
                    }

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
                                safeNotify('error', method === 'GET' ? 'Connection interrupted while reading data' : 'Network error while saving settings; check the result before retrying');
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
        val normalized = "$title|$message"
        val now = android.os.SystemClock.elapsedRealtime()
        if (now - (recentNotifications[normalized] ?: -60_000L) < 30_000L) return
        recentNotifications[normalized] = now
        while (recentNotifications.size > 64) recentNotifications.remove(recentNotifications.keys.first())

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
        if (rendererGone) { recreate(); return }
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

    private fun isServerPage(url: String?): Boolean =
        serverOrigin(url)?.let { it == serverOrigin(activeServerUrl ?: loadSavedServerUrl(this)) } == true

    private fun configureNotificationBridge(url: String?) {
        if (!WebViewFeature.isFeatureSupported(WebViewFeature.WEB_MESSAGE_LISTENER)) return
        val origin = serverOrigin(url) ?: return
        if (bridgeOrigin == origin) return
        if (bridgeOrigin != null) WebViewCompat.removeWebMessageListener(webView, "AndroidEvents")
        WebViewCompat.addWebMessageListener(webView, "AndroidEvents", setOf(origin)) { _, message, source, mainFrame, _ ->
            if (mainFrame && isServerPage(source.toString())) {
                runCatching {
                    val event = JSONObject(message.data ?: "{}")
                    AndroidNotificationBridge().notifyEvent(event.optString("kind"), event.optString("message").take(1000))
                }
            }
        }
        bridgeOrigin = origin
    }
}
