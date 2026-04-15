package io.axpert.platform

import android.os.Bundle
import android.widget.Button
import android.widget.EditText
import android.widget.TextView
import androidx.appcompat.app.AppCompatActivity

class SettingsActivity : AppCompatActivity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContentView(R.layout.activity_settings)

        val serverUrlInput = findViewById<EditText>(R.id.server_url_input)
        val saveButton = findViewById<Button>(R.id.save_settings_button)
        val cancelButton = findViewById<Button>(R.id.cancel_settings_button)
        val statusText = findViewById<TextView>(R.id.settings_status)

        serverUrlInput.setText(loadSavedServerUrl(this).orEmpty())

        saveButton.setOnClickListener {
            val normalizedUrl = normalizeServerUrl(serverUrlInput.text.toString())
            if (normalizedUrl == null) {
                statusText.text = "Enter a valid host or URL"
                return@setOnClickListener
            }
            saveServerUrl(this, normalizedUrl)
            statusText.text = "Saved"
            setResult(RESULT_OK)
            finish()
        }

        cancelButton.setOnClickListener {
            setResult(RESULT_CANCELED)
            finish()
        }
    }
}
