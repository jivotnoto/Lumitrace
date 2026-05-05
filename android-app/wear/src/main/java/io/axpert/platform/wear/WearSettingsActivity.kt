package io.axpert.platform.wear

import android.os.Bundle
import android.widget.Button
import android.widget.EditText
import android.widget.TextView
import android.widget.Toast
import androidx.fragment.app.FragmentActivity

class WearSettingsActivity : FragmentActivity() {

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContentView(R.layout.activity_wear_settings)

        val urlInput = findViewById<EditText>(R.id.wear_server_url)
        val userInput = findViewById<EditText>(R.id.wear_username)
        val passInput = findViewById<EditText>(R.id.wear_password)
        val saveBtn = findViewById<Button>(R.id.wear_save_btn)
        val statusTv = findViewById<TextView>(R.id.wear_settings_status)

        urlInput.setText(WearMainActivity.loadServerUrl(this).orEmpty())
        val creds = WearMainActivity.loadCredentials(this)
        if (creds != null) {
            userInput.setText(creds.first)
            passInput.setText(creds.second)
        }

        saveBtn.setOnClickListener {
            val rawUrl = urlInput.text.toString().trim()
            if (rawUrl.isBlank()) {
                statusTv.text = "Enter a server URL"
                return@setOnClickListener
            }
            val url = normalizeUrl(rawUrl)
            WearMainActivity.saveServerUrl(this, url)
            val u = userInput.text.toString().trim()
            val p = passInput.text.toString().trim()
            if (u.isNotBlank() && p.isNotBlank()) {
                WearMainActivity.saveCredentials(this, u, p)
            }
            Toast.makeText(this, "Saved", Toast.LENGTH_SHORT).show()
            finish()
        }
    }

    private fun normalizeUrl(raw: String): String {
        val withScheme = when {
            raw.startsWith("http://", true) -> raw
            raw.startsWith("https://", true) -> raw
            raw.contains(":8000") -> "http://$raw"
            else -> "https://$raw"
        }
        return withScheme.trimEnd('/') + "/"
    }
}
