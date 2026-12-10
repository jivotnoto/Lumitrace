package io.axpert.platform

import android.os.Bundle
import android.text.Editable
import android.text.TextWatcher
import android.widget.Button
import android.widget.EditText
import android.widget.TextView
import androidx.appcompat.app.AppCompatActivity
import java.io.BufferedReader
import java.io.InputStreamReader
import java.net.HttpURLConnection
import javax.net.ssl.SSLException

class SettingsActivity : AppCompatActivity() {
    private var connectionOk = false
    private var loginOk = false
    private var verifiedUrl: String? = null

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContentView(R.layout.activity_settings)

        val serverUrlInput = findViewById<EditText>(R.id.server_url_input)
        val usernameInput = findViewById<EditText>(R.id.username_input)
        val passwordInput = findViewById<EditText>(R.id.password_input)
        val testConnectionButton = findViewById<Button>(R.id.test_connection_button)
        val testLoginButton = findViewById<Button>(R.id.test_login_button)
        val saveButton = findViewById<Button>(R.id.save_settings_button)
        val cancelButton = findViewById<Button>(R.id.cancel_settings_button)
        val connectionStatus = findViewById<TextView>(R.id.connection_status)
        val loginStatus = findViewById<TextView>(R.id.login_status)
        val settingsStatus = findViewById<TextView>(R.id.settings_status)
        val widgetInterval = findViewById<android.widget.Spinner>(R.id.widget_refresh_interval)
        val widgetIntervals = listOf(5, 15, 30, 60)
        widgetInterval.adapter = android.widget.ArrayAdapter(this, android.R.layout.simple_spinner_dropdown_item,
            widgetIntervals.map { "$it minutes" })
        widgetInterval.setSelection(widgetIntervals.indexOf(loadWidgetRefreshMinutes(this)))

        serverUrlInput.setText(loadSavedServerUrl(this).orEmpty())
        val creds = loadSavedCredentials(this)
        if (creds != null) {
            usernameInput.setText(creds.first)
            passwordInput.setText(creds.second)
        }
        val savedUrl = loadSavedServerUrl(this)
        if (!savedUrl.isNullOrBlank()) {
            connectionOk = true
            verifiedUrl = savedUrl
            testLoginButton.isEnabled = true
            saveButton.isEnabled = true
        }

        serverUrlInput.addTextChangedListener(object : TextWatcher {
            override fun beforeTextChanged(s: CharSequence?, start: Int, count: Int, after: Int) {}
            override fun onTextChanged(s: CharSequence?, start: Int, before: Int, count: Int) {}
            override fun afterTextChanged(s: Editable?) {
                val normalizedUrl = normalizeServerUrl(s?.toString().orEmpty())
                if (normalizedUrl != null && normalizedUrl == verifiedUrl) {
                    return
                }
                connectionOk = false
                loginOk = false
                verifiedUrl = null
                testLoginButton.isEnabled = false
                saveButton.isEnabled = normalizedUrl != null
                connectionStatus.text = if (normalizedUrl == null) {
                    "Enter a valid host or URL"
                } else {
                    "URL changed. Test connection to verify widget HTTPS trust."
                }
                loginStatus.text = ""
            }
        })

        testConnectionButton.setOnClickListener {
            val normalizedUrl = normalizeServerUrl(serverUrlInput.text.toString())
            if (normalizedUrl == null) {
                connectionStatus.text = "✗ Enter a valid host or URL"
                return@setOnClickListener
            }
            connectionStatus.text = "Testing connection..."
            testConnectionButton.isEnabled = false
            connectionOk = false
            loginOk = false
            testLoginButton.isEnabled = false
            saveButton.isEnabled = false

            Thread {
                try {
                    val conn = openConnection(normalizedUrl)
                    conn.requestMethod = "GET"
                    conn.connectTimeout = 8000
                    conn.readTimeout = 8000
                    conn.instanceFollowRedirects = false
                    val code = conn.responseCode
                    conn.disconnect()
                    if (code in 200..299) {
                        runOnUiThread {
                            connectionOk = true
                            verifiedUrl = normalizedUrl
                            connectionStatus.text = "✓ Connected to server"
                            testConnectionButton.isEnabled = true
                            testLoginButton.isEnabled = true
                            if (usernameInput.text.isNotBlank() && passwordInput.text.isNotBlank()) {
                                saveButton.isEnabled = true
                            }
                        }
                    } else {
                        runOnUiThread {
                            connectionStatus.text = "✗ Server responded with code $code"
                            testConnectionButton.isEnabled = true
                        }
                    }
                } catch (e: Exception) {
                    if (e is SSLException) {
                        runCatching { inspectUntrustedServerCertificate(normalizedUrl) }
                            .onSuccess { certificate -> runOnUiThread {
                                testConnectionButton.isEnabled = true
                                if (isPinnedCertificate(this, serverOrigin(normalizedUrl), certificate.sha256)) {
                                    connectionStatus.text = "✗ The pinned certificate was found, but HTTPS still failed. Use a hostname/IP listed in the certificate and check its expiry."
                                    return@runOnUiThread
                                }
                                android.app.AlertDialog.Builder(this)
                                    .setTitle("Trust this server certificate?")
                                    .setMessage("Only continue if this fingerprint matches the certificate you imported in Volmon.\n\nSubject: ${certificate.subject}\nIssuer: ${certificate.issuer}\nSHA-256: ${certificate.sha256}\n\nThe pin is valid only for ${serverOrigin(normalizedUrl)}. Certificate expiry and hostname checks still apply.")
                                    .setPositiveButton("Trust this certificate") { _, _ ->
                                        savePinnedCertificate(this, serverOrigin(normalizedUrl)!!, certificate.sha256)
                                        testConnectionButton.performClick()
                                    }
                                    .setNegativeButton("Cancel", null).show()
                            }}
                            .onFailure { failure -> runOnUiThread {
                                connectionStatus.text = "✗ ${failure.message ?: "Certificate inspection failed"}"
                                testConnectionButton.isEnabled = true
                            }}
                        return@Thread
                    }
                    runOnUiThread {
                        connectionStatus.text = "✗ ${e.message ?: "Connection failed"}"
                        testConnectionButton.isEnabled = true
                    }
                }
            }.start()
        }

        testLoginButton.setOnClickListener {
            val url = verifiedUrl ?: return@setOnClickListener
            val username = usernameInput.text.toString().trim()
            val password = passwordInput.text.toString()
            if (username.isBlank() || password.isBlank()) {
                loginStatus.text = "✗ Enter username and password"
                return@setOnClickListener
            }
            loginStatus.text = "Verifying login..."
            testLoginButton.isEnabled = false

            Thread {
                try {
                    val loginUrl = url + "api/v1/auth/login"
                    val conn = openConnection(loginUrl)
                    conn.requestMethod = "POST"
                    conn.doOutput = true
                    conn.connectTimeout = 8000
                    conn.readTimeout = 8000
                    conn.setRequestProperty("Content-Type", "application/x-www-form-urlencoded")
                    val postData = "username=${java.net.URLEncoder.encode(username, "UTF-8")}&password=${java.net.URLEncoder.encode(password, "UTF-8")}"
                    conn.outputStream.use { it.write(postData.toByteArray()) }
                    val code = conn.responseCode
                    val body = readBody(conn)
                    conn.disconnect()
                    if (code == 200 && body.contains("username")) {
                        runOnUiThread {
                            loginOk = true
                            loginStatus.text = "✓ Login successful"
                            testLoginButton.isEnabled = true
                            saveButton.isEnabled = true
                        }
                    } else {
                        runOnUiThread {
                            loginOk = false
                            loginStatus.text = "✗ Invalid credentials (HTTP $code)"
                            testLoginButton.isEnabled = true
                        }
                    }
                } catch (e: Exception) {
                    runOnUiThread {
                        loginStatus.text = "✗ ${e.message ?: "Login failed"}"
                        testLoginButton.isEnabled = true
                    }
                }
            }.start()
        }

        saveButton.setOnClickListener {
            val normalizedUrl = normalizeServerUrl(serverUrlInput.text.toString())
            if (normalizedUrl == null) {
                settingsStatus.text = "Enter a valid URL and test connection first"
                return@setOnClickListener
            }
            saveServerUrl(this, normalizedUrl)
            saveWidgetRefreshMinutes(this, widgetIntervals[widgetInterval.selectedItemPosition])
            val username = usernameInput.text.toString().trim()
            val password = passwordInput.text.toString()
            if (username.isNotBlank() && password.isNotBlank()) {
                try { saveCredentials(this, username, password) } catch (_: Exception) {
                    settingsStatus.text = "Could not encrypt credentials. Existing credentials were retained."
                    return@setOnClickListener
                }
            }
            LumitraceWidget.requestRefresh(this)
            settingsStatus.text = "Saved"
            setResult(RESULT_OK)
            finish()
        }

        cancelButton.setOnClickListener {
            setResult(RESULT_CANCELED)
            finish()
        }
    }

    private fun openConnection(urlStr: String): HttpURLConnection {
        return openTrustedConnection(this, urlStr)
    }

    private fun readBody(conn: HttpURLConnection): String {
        return try {
            val stream = if (conn.responseCode in 200..299) conn.inputStream else conn.errorStream
            BufferedReader(InputStreamReader(stream ?: return "")).use { it.readText() }
        } catch (_: Exception) { "" }
    }
}
