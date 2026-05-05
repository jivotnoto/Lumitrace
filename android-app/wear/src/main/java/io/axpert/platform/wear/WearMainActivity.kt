package io.axpert.platform.wear

import android.content.Context
import android.content.Intent
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.view.View
import android.widget.ImageButton
import android.widget.ProgressBar
import android.widget.TextView
import androidx.fragment.app.FragmentActivity
import java.io.BufferedReader
import java.io.InputStreamReader
import java.net.HttpURLConnection
import java.net.URL
import java.time.OffsetDateTime
import java.time.format.DateTimeFormatter
import java.util.Locale
import javax.net.ssl.HttpsURLConnection
import javax.net.ssl.SSLContext
import javax.net.ssl.TrustManager
import javax.net.ssl.X509TrustManager
import kotlin.concurrent.thread
import org.json.JSONObject

class WearMainActivity : FragmentActivity() {

    private lateinit var pvValue: TextView
    private lateinit var loadValue: TextView
    private lateinit var battValue: TextView
    private lateinit var gridValue: TextView
    private lateinit var statusLine: TextView
    private lateinit var modeLine: TextView
    private lateinit var refreshBtn: ImageButton
    private lateinit var progressBar: ProgressBar

    private val handler = Handler(Looper.getMainLooper())
    private val autoRefreshInterval = 10_000L
    private var refreshRunnable: Runnable? = null

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContentView(R.layout.activity_wear_main)

        pvValue = findViewById(R.id.wear_pv_value)
        loadValue = findViewById(R.id.wear_load_value)
        battValue = findViewById(R.id.wear_batt_value)
        gridValue = findViewById(R.id.wear_grid_value)
        statusLine = findViewById(R.id.wear_status_line)
        modeLine = findViewById(R.id.wear_mode_line)
        refreshBtn = findViewById(R.id.wear_refresh_btn)
        progressBar = findViewById(R.id.wear_progress)

        refreshBtn.setOnClickListener { fetchData() }

        statusLine.setOnLongClickListener {
            startActivity(Intent(this, WearSettingsActivity::class.java))
            true
        }

        val serverUrl = loadServerUrl(this)
        if (serverUrl.isNullOrBlank()) {
            startActivity(Intent(this, WearSettingsActivity::class.java))
        }
    }

    override fun onResume() {
        super.onResume()
        fetchData()
        startAutoRefresh()
    }

    override fun onPause() {
        super.onPause()
        stopAutoRefresh()
    }

    private fun startAutoRefresh() {
        stopAutoRefresh()
        refreshRunnable = object : Runnable {
            override fun run() {
                fetchData()
                handler.postDelayed(this, autoRefreshInterval)
            }
        }
        handler.postDelayed(refreshRunnable!!, autoRefreshInterval)
    }

    private fun stopAutoRefresh() {
        refreshRunnable?.let { handler.removeCallbacks(it) }
        refreshRunnable = null
    }

    private fun fetchData() {
        val serverUrl = loadServerUrl(this)
        if (serverUrl.isNullOrBlank()) {
            statusLine.text = "Long-press to set server"
            return
        }

        progressBar.visibility = View.VISIBLE
        refreshBtn.isEnabled = false

        thread {
            try {
                val baseUrl = serverUrl.trimEnd('/')
                val creds = loadCredentials(this)
                var sessionCookie: String? = null

                // Login
                if (creds != null) {
                    val loginConn = openConnection("$baseUrl/api/v1/auth/login")
                    loginConn.requestMethod = "POST"
                    loginConn.setRequestProperty("Content-Type", "application/x-www-form-urlencoded")
                    loginConn.doOutput = true
                    loginConn.connectTimeout = 6000
                    loginConn.readTimeout = 6000
                    val body = "username=${java.net.URLEncoder.encode(creds.first, "UTF-8")}&password=${java.net.URLEncoder.encode(creds.second, "UTF-8")}"
                    loginConn.outputStream.use { it.write(body.toByteArray()) }
                    if (loginConn.responseCode == 200) {
                        sessionCookie = loginConn.headerFields["Set-Cookie"]
                            ?.joinToString("; ") { it.split(";")[0] }
                    }
                    loginConn.disconnect()
                }

                // Fetch data
                val dataConn = openConnection("$baseUrl/api/v1/inverter/current")
                dataConn.requestMethod = "GET"
                dataConn.connectTimeout = 6000
                dataConn.readTimeout = 6000
                if (sessionCookie != null) {
                    dataConn.setRequestProperty("Cookie", sessionCookie)
                }

                val code = dataConn.responseCode
                if (code != 200) {
                    dataConn.disconnect()
                    val msg = when (code) {
                        401 -> "Login failed"
                        403 -> "Access denied"
                        else -> "HTTP $code"
                    }
                    runOnUiThread {
                        statusLine.text = msg
                        progressBar.visibility = View.GONE
                        refreshBtn.isEnabled = true
                    }
                    return@thread
                }

                val json = BufferedReader(InputStreamReader(dataConn.inputStream)).use { it.readText() }
                dataConn.disconnect()
                val obj = JSONObject(json)
                val metrics = obj.optJSONObject("metrics") ?: obj
                val alerts = obj.optJSONObject("alerts")

                val pv1 = metrics.optDouble("pv_power", 0.0).toInt()
                val pv2 = metrics.optDouble("pv2_power", 0.0).toInt()
                val pvTotal = metrics.optDouble("pv_total_power", (pv1 + pv2).toDouble()).toInt()
                val load = metrics.optDouble("ac_output_active_power", 0.0).toInt()
                val soc = metrics.optInt("battery_capacity", 0)
                val grid = metrics.optDouble("grid_power", 0.0).toInt()
                val mode = alerts?.optString("mode") ?: ""
                val stale = obj.optBoolean("stale", false)
                val collectedAt = obj.optString("collected_at")

                val modeLabel = when (mode) {
                    "B" -> "Battery"
                    "L" -> "Grid"
                    "S" -> "Standby"
                    "F" -> "FAULT"
                    "H" -> "Eco"
                    "P" -> "Power On"
                    else -> mode
                }

                val timeStr = try {
                    if (collectedAt.isNotBlank()) {
                        OffsetDateTime.parse(collectedAt)
                            .format(DateTimeFormatter.ofPattern("HH:mm"))
                    } else "now"
                } catch (_: Exception) { "now" }

                runOnUiThread {
                    pvValue.text = formatW(pvTotal)
                    loadValue.text = formatW(load)
                    battValue.text = "$soc%"
                    gridValue.text = formatW(grid)
                    modeLine.text = modeLabel
                    statusLine.text = if (stale) "Stale" else "Updated $timeStr"
                    progressBar.visibility = View.GONE
                    refreshBtn.isEnabled = true
                }
            } catch (e: Exception) {
                runOnUiThread {
                    statusLine.text = e.message?.take(30) ?: "Error"
                    progressBar.visibility = View.GONE
                    refreshBtn.isEnabled = true
                }
            }
        }
    }

    private fun formatW(value: Int): String =
        if (kotlin.math.abs(value) >= 1000) {
            String.format(Locale.US, "%.1fk", value / 1000.0)
        } else {
            "${value}W"
        }

    private fun openConnection(urlStr: String): HttpURLConnection {
        val conn = URL(urlStr).openConnection() as HttpURLConnection
        if (conn is HttpsURLConnection) {
            val trustAll = arrayOf<TrustManager>(@Suppress("CustomX509TrustManager") object : X509TrustManager {
                @Suppress("TrustAllX509TrustManager")
                override fun checkClientTrusted(chain: Array<java.security.cert.X509Certificate>?, authType: String?) {}
                @Suppress("TrustAllX509TrustManager")
                override fun checkServerTrusted(chain: Array<java.security.cert.X509Certificate>?, authType: String?) {}
                override fun getAcceptedIssuers(): Array<java.security.cert.X509Certificate> = arrayOf()
            })
            val sslContext = SSLContext.getInstance("TLS")
            sslContext.init(null, trustAll, java.security.SecureRandom())
            conn.sslSocketFactory = sslContext.socketFactory
            conn.hostnameVerifier = javax.net.ssl.HostnameVerifier { _, _ -> true }
        }
        return conn
    }

    companion object {
        private const val PREFS = "lumitrace_wear_prefs"

        fun loadServerUrl(ctx: Context): String? =
            ctx.getSharedPreferences(PREFS, Context.MODE_PRIVATE).getString("server_url", null)

        fun saveServerUrl(ctx: Context, url: String) {
            ctx.getSharedPreferences(PREFS, Context.MODE_PRIVATE).edit()
                .putString("server_url", url).apply()
        }

        fun loadCredentials(ctx: Context): Pair<String, String>? {
            val prefs = ctx.getSharedPreferences(PREFS, Context.MODE_PRIVATE)
            val u = prefs.getString("username", null) ?: return null
            val p = prefs.getString("password", null) ?: return null
            return Pair(u, p)
        }

        fun saveCredentials(ctx: Context, username: String, password: String) {
            ctx.getSharedPreferences(PREFS, Context.MODE_PRIVATE).edit()
                .putString("username", username)
                .putString("password", password)
                .apply()
        }
    }
}
