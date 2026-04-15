package io.axpert.platform

import android.annotation.SuppressLint
import android.app.AlertDialog
import android.graphics.Bitmap
import android.os.Bundle
import android.text.InputType
import android.webkit.SslErrorHandler
import android.webkit.WebResourceError
import android.webkit.WebResourceRequest
import android.webkit.WebView
import android.webkit.WebViewClient
import android.widget.EditText
import android.widget.LinearLayout
import android.widget.Toast
import androidx.appcompat.app.AppCompatActivity
import androidx.webkit.WebSettingsCompat
import androidx.webkit.WebViewFeature
import org.json.JSONObject

class MainActivity : AppCompatActivity() {
    private data class PendingLogin(val username: String, val password: String)

    private lateinit var webView: WebView
    private var pendingLogin: PendingLogin? = null
    private var activeServerUrl: String? = null

    @SuppressLint("SetJavaScriptEnabled")
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        webView = WebView(this)
        setContentView(webView)

        webView.settings.javaScriptEnabled = true
        webView.settings.domStorageEnabled = true
        if (WebViewFeature.isFeatureSupported(WebViewFeature.ALGORITHMIC_DARKENING)) {
            WebSettingsCompat.setAlgorithmicDarkeningAllowed(webView.settings, true)
        }

        webView.webViewClient = object : WebViewClient() {
            override fun onPageStarted(view: WebView?, url: String?, favicon: Bitmap?) {
                supportActionBar?.subtitle = url
            }

            override fun shouldOverrideUrlLoading(view: WebView?, request: WebResourceRequest?): Boolean = false

            override fun onPageFinished(view: WebView?, url: String?) {
                val credentials = pendingLogin ?: return
                pendingLogin = null
                submitLogin(credentials)
            }

            override fun onReceivedError(view: WebView?, request: WebResourceRequest?, error: WebResourceError?) {
                if (request?.isForMainFrame == true) {
                    Toast.makeText(
                        this@MainActivity,
                        error?.description ?: "Unable to load the server.",
                        Toast.LENGTH_LONG,
                    ).show()
                    showSetupDialog(force = false)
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

        val serverUrl = intent.getStringExtra("server_url") ?: loadSavedServerUrl()
        if (serverUrl.isNullOrBlank()) {
            showSetupDialog(force = true)
        } else {
            loadServer(serverUrl, pendingLogin = null)
        }
    }

    private fun loadSavedServerUrl(): String? =
        getSharedPreferences(PREFERENCES_NAME, MODE_PRIVATE).getString(KEY_SERVER_URL, null)

    private fun loadSavedUsername(): String =
        getSharedPreferences(PREFERENCES_NAME, MODE_PRIVATE).getString(KEY_USERNAME, "") ?: ""

    private fun saveServerConfig(serverUrl: String, username: String) {
        getSharedPreferences(PREFERENCES_NAME, MODE_PRIVATE)
            .edit()
            .putString(KEY_SERVER_URL, serverUrl)
            .putString(KEY_USERNAME, username)
            .apply()
    }

    private fun showSetupDialog(force: Boolean) {
        val container = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            val padding = (24 * resources.displayMetrics.density).toInt()
            setPadding(padding, padding / 2, padding, 0)
        }
        val serverField = EditText(this).apply {
            hint = "https://axpert.local:8443/"
            inputType = InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_VARIATION_URI
            setText(activeServerUrl ?: loadSavedServerUrl().orEmpty())
        }
        val usernameField = EditText(this).apply {
            hint = "Username"
            inputType = InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_VARIATION_PERSON_NAME
            setText(loadSavedUsername())
        }
        val passwordField = EditText(this).apply {
            hint = "Password"
            inputType = InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_VARIATION_PASSWORD
        }
        container.addView(serverField)
        container.addView(usernameField)
        container.addView(passwordField)

        val dialog = AlertDialog.Builder(this)
            .setTitle("Connect to server")
            .setMessage("Enter the inverter platform address. Username and password are optional, but if you provide them the app will sign in after the first page load.")
            .setView(container)
            .setPositiveButton("Save", null)
            .apply {
                if (!force) {
                    setNegativeButton("Cancel", null)
                }
            }
            .create()

        dialog.setOnShowListener {
            dialog.getButton(AlertDialog.BUTTON_POSITIVE).setOnClickListener {
                val normalizedUrl = normalizeServerUrl(serverField.text.toString())
                if (normalizedUrl == null) {
                    serverField.error = "Enter a valid host or URL"
                    return@setOnClickListener
                }

                val username = usernameField.text.toString().trim()
                val password = passwordField.text.toString()
                saveServerConfig(normalizedUrl, username)
                loadServer(
                    normalizedUrl,
                    pendingLogin = if (username.isNotBlank() && password.isNotBlank()) {
                        PendingLogin(username, password)
                    } else {
                        null
                    },
                )
                dialog.dismiss()
            }
        }

        dialog.setCancelable(!force)
        dialog.show()
    }

    private fun normalizeServerUrl(rawValue: String): String? {
        val trimmed = rawValue.trim()
        if (trimmed.isBlank()) {
            return null
        }
        val withScheme = when {
            trimmed.startsWith("http://", ignoreCase = true) -> trimmed
            trimmed.startsWith("https://", ignoreCase = true) -> trimmed
            trimmed.contains(":8000") -> "http://$trimmed"
            else -> "https://$trimmed"
        }
        return withScheme.trimEnd('/') + "/"
    }

    private fun loadServer(serverUrl: String, pendingLogin: PendingLogin?) {
        activeServerUrl = serverUrl
        this.pendingLogin = pendingLogin
        webView.loadUrl(serverUrl)
    }

    private fun submitLogin(credentials: PendingLogin) {
        val loginScript = """
            (function() {
              const form = document.getElementById('login-form');
              const username = form ? form.querySelector('input[name="username"]') : null;
              const password = form ? form.querySelector('input[name="password"]') : null;
              if (!form || !username || !password) {
                return 'missing-form';
              }
              username.value = ${JSONObject.quote(credentials.username)};
              password.value = ${JSONObject.quote(credentials.password)};
              form.dispatchEvent(new Event('submit', { bubbles: true, cancelable: true }));
              return 'submitted';
            })();
        """.trimIndent()
        webView.evaluateJavascript(loginScript, null)
    }

    companion object {
        private const val PREFERENCES_NAME = "axpert_platform_prefs"
        private const val KEY_SERVER_URL = "server_url"
        private const val KEY_USERNAME = "username"
    }
}
