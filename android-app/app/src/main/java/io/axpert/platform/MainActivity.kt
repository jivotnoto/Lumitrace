package io.axpert.platform

import android.annotation.SuppressLint
import android.app.AlertDialog
import android.graphics.Bitmap
import android.content.Intent
import android.os.Bundle
import android.webkit.CookieManager
import android.webkit.SslErrorHandler
import android.webkit.WebResourceError
import android.webkit.WebResourceRequest
import android.webkit.WebSettings
import android.webkit.WebView
import android.webkit.WebViewClient
import android.widget.Button
import android.widget.TextView
import android.widget.Toast
import androidx.appcompat.app.AppCompatActivity
import androidx.webkit.WebSettingsCompat
import androidx.webkit.WebViewFeature

class MainActivity : AppCompatActivity() {
    private lateinit var webView: WebView
    private lateinit var serverStatusText: TextView
    private lateinit var cookieManager: CookieManager
    private var activeServerUrl: String? = null
    private var autoLoginDone = false
    private var wasBackgrounded = false

    @SuppressLint("SetJavaScriptEnabled")
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContentView(R.layout.activity_main)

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
        webView.settings.useWideViewPort = true
        webView.settings.loadWithOverviewMode = true
        webView.settings.builtInZoomControls = true
        webView.settings.displayZoomControls = false
        webView.settings.setSupportZoom(true)
        webView.settings.cacheMode = WebSettings.LOAD_DEFAULT
        cookieManager.setAcceptCookie(true)
        cookieManager.setAcceptThirdPartyCookies(webView, true)
        if (WebViewFeature.isFeatureSupported(WebViewFeature.ALGORITHMIC_DARKENING)) {
            WebSettingsCompat.setAlgorithmicDarkeningAllowed(webView.settings, true)
        }

        webView.webViewClient = object : WebViewClient() {
            override fun onPageStarted(view: WebView?, url: String?, favicon: Bitmap?) {
                supportActionBar?.subtitle = url
            }

            override fun onPageFinished(view: WebView?, url: String?) {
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
                    openSettings()
                }
            }

            override fun onReceivedSslError(view: WebView?, handler: SslErrorHandler, error: android.net.http.SslError?) {
                AlertDialog.Builder(this@MainActivity)
                    .setTitle("Certificate warning")
                    .setMessage("This server is using a self-signed or private CA certificate. Proceed only if you trust your local inverter server.")
                    .setPositiveButton("Trust once") { _, _ -> handler.proceed() }
                    .setNegativeButton("Cancel") { _, _ -> handler.cancel() }
                    .show()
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
        webView.loadUrl(serverUrl)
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
