package io.axpert.platform.wear

import android.os.Bundle
import android.app.AlertDialog
import kotlin.concurrent.thread
import android.widget.Button
import android.widget.EditText
import android.widget.TextView
import android.widget.Switch
import androidx.fragment.app.FragmentActivity

class WearSettingsActivity : FragmentActivity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContentView(R.layout.activity_wear_settings)
        val prefs = getSharedPreferences("lumitrace_wear_prefs", MODE_PRIVATE)
        val url = findViewById<EditText>(R.id.wear_server_url)
        val user = findViewById<EditText>(R.id.wear_username)
        val password = findViewById<EditText>(R.id.wear_password)
        val trust = findViewById<Button>(R.id.wear_trust_server)
        val save = findViewById<Button>(R.id.wear_save_btn)
        var fingerprint = prefs.getString("certificate_pin", "").orEmpty()
        var pinOrigin = prefs.getString("pin_origin", "").orEmpty()
        val allowPrivate = findViewById<Switch>(R.id.wear_allow_private_certificate)
        val status = findViewById<TextView>(R.id.wear_settings_status)
        url.setText(prefs.getString("server_url", "")); user.setText(prefs.getString("username", ""))
        password.setText(SecurePreferences.load(this, "password").orEmpty())
        allowPrivate.isChecked = prefs.getBoolean("allow_private_certificate", fingerprint.isNotBlank())
        trust.isEnabled = allowPrivate.isChecked
        allowPrivate.setOnCheckedChangeListener { _, enabled -> trust.isEnabled = enabled }
        trust.setOnClickListener {
            val base = try { wearOrigin(url.text.toString()) } catch (error: Exception) {
                status.text = error.message; return@setOnClickListener
            }
            trust.isEnabled = false; save.isEnabled = false; url.isEnabled = false; allowPrivate.isEnabled = false
            status.text = "Checking server certificate..."
            thread(name = "wear-certificate-enrollment") {
                val result = runCatching { probeServerCertificate(base) }
                runOnUiThread {
                    if (isFinishing || isDestroyed) return@runOnUiThread
                    trust.isEnabled = allowPrivate.isChecked; save.isEnabled = true; url.isEnabled = true; allowPrivate.isEnabled = true
                    result.onSuccess { certificate ->
                        status.text = "Confirm trust to continue"
                        AlertDialog.Builder(this)
                            .setTitle("Trust this server?")
                            .setMessage("$base\nIssuer: ${certificate.issuer}\n\nOnly continue on your trusted network. First-time trust cannot prove who owns this server. Future certificate changes will be blocked.")
                            .setNegativeButton("Cancel") { _, _ -> status.text = "Certificate trust unchanged" }
                            .setPositiveButton("Trust") { _, _ ->
                                fingerprint = certificate.fingerprint; pinOrigin = base
                                status.text = "Certificate trusted for $base. Tap Save."
                            }.show()
                    }.onFailure { status.text = "Certificate check failed: ${it.message}" }
                }
            }
        }
        save.setOnClickListener {
            try {
                val base = wearOrigin(url.text.toString())
                selectedCertificatePin(allowPrivate.isChecked, fingerprint, pinOrigin, base)
                require(user.text.isBlank() == password.text.isBlank()) { "Enter username and password, or neither" }
                SecurePreferences.save(this, "password", password.text.toString())
                SecurePreferences.save(this, "session_cookie", "")
                prefs.edit().putString("server_url", base).putString("username", user.text.toString().trim())
                    .putString("certificate_pin", fingerprint)
                    .putBoolean("allow_private_certificate", allowPrivate.isChecked)
                    .putString("pin_origin", pinOrigin).apply()
                finish()
            } catch (error: Exception) { status.text = error.message }
        }
    }
}
