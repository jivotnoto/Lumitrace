package io.axpert.platform

import android.app.PendingIntent
import android.app.AlarmManager
import android.appwidget.AppWidgetManager
import android.appwidget.AppWidgetProvider
import android.content.ComponentName
import android.content.Context
import android.content.Intent
import android.os.SystemClock
import android.widget.RemoteViews
import java.net.HttpURLConnection
import java.io.BufferedReader
import java.io.InputStreamReader
import java.net.ConnectException
import java.net.SocketTimeoutException
import java.net.URL
import java.time.OffsetDateTime
import java.time.format.DateTimeFormatter
import java.util.Locale
import javax.net.ssl.HostnameVerifier
import javax.net.ssl.HttpsURLConnection
import javax.net.ssl.SSLContext
import javax.net.ssl.TrustManager
import javax.net.ssl.TrustManagerFactory
import javax.net.ssl.X509TrustManager
import org.json.JSONObject
import kotlin.concurrent.thread

class LumitraceWidget : AppWidgetProvider() {

    companion object {
        const val ACTION_REFRESH = "io.axpert.platform.WIDGET_REFRESH"
        private const val ACTION_PERIODIC_REFRESH = "io.axpert.platform.WIDGET_PERIODIC_REFRESH"
        private const val EXTRA_TARGET_WIDGET_ID = "io.axpert.platform.WIDGET_ID"
        private const val PERIODIC_REFRESH_REQUEST_CODE = 24_423
        private const val PERIODIC_REFRESH_INTERVAL_MS = 15 * 60 * 1000L

        fun requestRefresh(context: Context, appWidgetId: Int? = null) {
            val intent = Intent(context, LumitraceWidget::class.java).apply {
                action = ACTION_REFRESH
                addFlags(Intent.FLAG_RECEIVER_FOREGROUND)
                if (appWidgetId != null) {
                    putExtra(EXTRA_TARGET_WIDGET_ID, appWidgetId)
                }
            }
            context.applicationContext.sendBroadcast(intent)
        }

        private fun periodicRefreshIntent(context: Context): PendingIntent =
            PendingIntent.getBroadcast(
                context.applicationContext,
                PERIODIC_REFRESH_REQUEST_CODE,
                Intent(context.applicationContext, LumitraceWidget::class.java).apply {
                    action = ACTION_PERIODIC_REFRESH
                    addFlags(Intent.FLAG_RECEIVER_FOREGROUND)
                },
                PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE,
            )

        private fun schedulePeriodicRefresh(context: Context) {
            val appContext = context.applicationContext
            val manager = AppWidgetManager.getInstance(appContext)
            val ids = manager.getAppWidgetIds(ComponentName(appContext, LumitraceWidget::class.java))
            val alarm = appContext.getSystemService(AlarmManager::class.java)
            val pendingIntent = periodicRefreshIntent(appContext)
            alarm.cancel(pendingIntent)
            if (ids.isEmpty()) return
            alarm.setInexactRepeating(
                AlarmManager.ELAPSED_REALTIME_WAKEUP,
                SystemClock.elapsedRealtime() + PERIODIC_REFRESH_INTERVAL_MS,
                PERIODIC_REFRESH_INTERVAL_MS,
                pendingIntent,
            )
        }

        private fun cancelPeriodicRefresh(context: Context) {
            context.applicationContext
                .getSystemService(AlarmManager::class.java)
                .cancel(periodicRefreshIntent(context.applicationContext))
        }
    }

    override fun onReceive(context: Context, intent: Intent) {
        val pendingResult = goAsync()
        if (
            intent.action == ACTION_REFRESH ||
            intent.action == ACTION_PERIODIC_REFRESH ||
            intent.action == AppWidgetManager.ACTION_APPWIDGET_UPDATE ||
            intent.action == Intent.ACTION_BOOT_COMPLETED ||
            intent.action == Intent.ACTION_MY_PACKAGE_REPLACED
        ) {
            val mgr = AppWidgetManager.getInstance(context)
            val allIds = mgr.getAppWidgetIds(ComponentName(context, LumitraceWidget::class.java))
            val ids = if (intent.action == AppWidgetManager.ACTION_APPWIDGET_UPDATE) {
                (intent.getIntArrayExtra(AppWidgetManager.EXTRA_APPWIDGET_IDS) ?: intArrayOf())
                    .takeIf { it.isNotEmpty() } ?: allIds
            } else if (intent.hasExtra(EXTRA_TARGET_WIDGET_ID)) {
                intArrayOf(intent.getIntExtra(EXTRA_TARGET_WIDGET_ID, AppWidgetManager.INVALID_APPWIDGET_ID))
                    .filter { it != AppWidgetManager.INVALID_APPWIDGET_ID }
                    .toIntArray()
            } else {
                allIds
            }
            schedulePeriodicRefresh(context)
            thread {
                try {
                    for (id in ids) {
                        updateWidgetSync(context, mgr, id)
                    }
                } finally {
                    pendingResult.finish()
                }
            }
        } else {
            super.onReceive(context, intent)
            pendingResult.finish()
        }
    }

    override fun onUpdate(context: Context, appWidgetManager: AppWidgetManager, appWidgetIds: IntArray) {
        // Handled in onReceive with goAsync() for proper lifecycle
    }

    override fun onEnabled(context: Context) {
        super.onEnabled(context)
        schedulePeriodicRefresh(context)
        requestRefresh(context)
    }

    override fun onDisabled(context: Context) {
        super.onDisabled(context)
        cancelPeriodicRefresh(context)
    }

    private fun updateWidgetSync(context: Context, appWidgetManager: AppWidgetManager, appWidgetId: Int) {
        val views = RemoteViews(context.packageName, R.layout.widget_layout)

        // Tap anywhere on the widget → open app
        val launchIntent = Intent(context, MainActivity::class.java).apply {
            flags = Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_CLEAR_TOP
        }
        val launchPending = PendingIntent.getActivity(
            context, appWidgetId, launchIntent, PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE
        )
        views.setOnClickPendingIntent(R.id.widget_root, launchPending)

        // Refresh button
        val refreshIntent = Intent(context, LumitraceWidget::class.java).apply {
            action = ACTION_REFRESH
            addFlags(Intent.FLAG_RECEIVER_FOREGROUND)
            putExtra(EXTRA_TARGET_WIDGET_ID, appWidgetId)
        }
        val refreshPending = PendingIntent.getBroadcast(
            context, appWidgetId + 10_000, refreshIntent, PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE
        )
        views.setOnClickPendingIntent(R.id.widget_refresh_btn, refreshPending)

        views.setTextViewText(R.id.widget_status_line, "Refreshing...")
        appWidgetManager.updateAppWidget(appWidgetId, views)

        val result = fetchInverterData(context)
        val data = result.snapshot
        if (data != null) {
            views.setTextViewText(R.id.widget_pv_value, "${data.pvPower} W")
            views.setTextViewText(R.id.widget_load_value, "${data.loadPower} W")
            views.setTextViewText(R.id.widget_battery_value, "${data.batterySoc}%")
            views.setTextViewText(R.id.widget_grid_value, "${data.gridPower} W")
            views.setTextViewText(R.id.widget_status_line, buildStatusLine(data))
        } else {
            views.setTextViewText(R.id.widget_pv_value, "--")
            views.setTextViewText(R.id.widget_load_value, "--")
            views.setTextViewText(R.id.widget_battery_value, "--")
            views.setTextViewText(R.id.widget_grid_value, "--")
            views.setTextViewText(R.id.widget_status_line, result.message)
        }
        appWidgetManager.updateAppWidget(appWidgetId, views)
    }

    private data class InverterSnapshot(
        val pvPower: Int,
        val loadPower: Int,
        val batterySoc: Int,
        val gridPower: Int,
        val batteryVoltage: Double?,
        val collectedAt: String?,
        val stale: Boolean,
        val source: String?,
        val error: String?,
    )

    private data class WidgetFetchResult(
        val snapshot: InverterSnapshot? = null,
        val message: String = "Widget unavailable",
    )

    private fun fetchInverterData(context: Context): WidgetFetchResult {
        val serverUrl = loadSavedServerUrl(context)
            ?: return WidgetFetchResult(message = "Open the app and save your server first")
        if (serverUrl.isBlank()) {
            return WidgetFetchResult(message = "Open the app and save your server first")
        }
        val creds = loadSavedCredentials(context)
        val baseUrl = serverUrl.trimEnd('/')

        return try {
            var sessionCookie: String? = null
            if (creds != null) {
                val loginConn = openConnection(context, "$baseUrl/api/v1/auth/login").apply {
                    requestMethod = "POST"
                    setRequestProperty("Content-Type", "application/x-www-form-urlencoded")
                    doOutput = true
                    connectTimeout = 8000
                    readTimeout = 8000
                }
                val body = "username=${java.net.URLEncoder.encode(creds.first, "UTF-8")}&password=${java.net.URLEncoder.encode(creds.second, "UTF-8")}"
                loginConn.outputStream.use { it.write(body.toByteArray()) }
                if (loginConn.responseCode == 200) {
                    sessionCookie = loginConn.headerFields["Set-Cookie"]
                        ?.joinToString("; ") { it.split(";")[0] }
                }
                loginConn.disconnect()
            }

            val dataConn = openConnection(context, "$baseUrl/api/v1/inverter/current").apply {
                requestMethod = "GET"
                connectTimeout = 8000
                readTimeout = 8000
                if (sessionCookie != null) {
                    setRequestProperty("Cookie", sessionCookie)
                }
            }

            val code = dataConn.responseCode
            if (code != 200) {
                dataConn.disconnect()
                val message = when (code) {
                    401 -> "Widget login failed. Re-save credentials in the app"
                    403 -> "Server denied widget access"
                    503 -> "Inverter data is not ready yet"
                    else -> "Server responded with HTTP $code"
                }
                return WidgetFetchResult(message = message)
            }

            val json = BufferedReader(InputStreamReader(dataConn.inputStream)).use { it.readText() }
            dataConn.disconnect()

            val obj = JSONObject(json)
            val metrics = obj.optJSONObject("metrics") ?: obj
            val alerts = obj.optJSONObject("alerts")
            WidgetFetchResult(
                snapshot = InverterSnapshot(
                    pvPower = metrics.optDouble("pv_total_power", metrics.optDouble("pv_power", metrics.optDouble("pv1_input_power", 0.0))).toInt(),
                    loadPower = metrics.optDouble("ac_output_active_power", metrics.optDouble("output_active_power", 0.0)).toInt(),
                    batterySoc = metrics.optInt("battery_capacity", 0),
                    gridPower = metrics.optDouble("grid_power", 0.0).toInt(),
                    batteryVoltage = metrics.optDouble("battery_voltage", Double.NaN).takeIf { !it.isNaN() },
                    collectedAt = obj.optString("collected_at").takeIf { it.isNotBlank() },
                    stale = obj.optBoolean("stale", false),
                    source = obj.optString("source").takeIf { it.isNotBlank() },
                    error = alerts?.optString("error")?.takeIf { !it.isNullOrBlank() },
                ),
                message = "Updated",
            )
        } catch (exc: Exception) {
            WidgetFetchResult(message = connectionFailureMessage(serverUrl, exc))
        }
    }

    private fun buildStatusLine(data: InverterSnapshot): String {
        val parts = mutableListOf<String>()
        when {
            data.error != null -> parts += data.error
            data.stale -> parts += "Stale data"
            else -> parts += "Updated ${formatCollectedAt(data.collectedAt)}"
        }
        data.batteryVoltage?.let { parts += String.format(Locale.US, "%.1fV batt", it) }
        data.source?.takeIf { it != "usb" }?.uppercase(Locale.ROOT)?.let { parts += it }
        return parts.joinToString(" • ")
    }

    private fun formatCollectedAt(value: String?): String {
        if (value.isNullOrBlank()) {
            return "just now"
        }
        return try {
            OffsetDateTime.parse(value).format(DateTimeFormatter.ofPattern("HH:mm"))
        } catch (_: Exception) {
            value
        }
    }

    private fun connectionFailureMessage(serverUrl: String, exc: Exception): String =
        when (exc) {
            is SocketTimeoutException, is ConnectException -> {
                val host = runCatching { URL(serverUrl).host }.getOrNull().orEmpty()
                if (host.isBlank()) {
                    "Cannot reach server. Open Settings and save the current URL"
                } else {
                    "Cannot reach $host. Check Wi-Fi/server IP, then re-save Settings"
                }
            }
            is javax.net.ssl.SSLException ->
                "HTTPS trust failed. Test connection in Settings, then save"
            else -> exc.message ?: "Unable to refresh widget"
        }

    private fun openConnection(context: Context, urlStr: String): HttpURLConnection {
        val conn = URL(urlStr).openConnection() as HttpURLConnection
        if (conn is HttpsURLConnection) {
            val sslContext = SSLContext.getInstance("TLS")
            if (isConnectionVerified(context)) {
                // The user already verified the local server in Settings, so let the widget
                // follow the same relaxed trust model instead of silently failing on self-signed certs.
                val trustAll = arrayOf<TrustManager>(@Suppress("CustomX509TrustManager") object : X509TrustManager {
                    @Suppress("TrustAllX509TrustManager")
                    override fun checkClientTrusted(chain: Array<java.security.cert.X509Certificate>?, authType: String?) {}
                    @Suppress("TrustAllX509TrustManager")
                    override fun checkServerTrusted(chain: Array<java.security.cert.X509Certificate>?, authType: String?) {}
                    override fun getAcceptedIssuers(): Array<java.security.cert.X509Certificate> = arrayOf()
                })
                sslContext.init(null, trustAll, java.security.SecureRandom())
            } else {
                val tmf = TrustManagerFactory.getInstance(TrustManagerFactory.getDefaultAlgorithm())
                tmf.init(null as java.security.KeyStore?)
                sslContext.init(null, tmf.trustManagers, java.security.SecureRandom())
            }
            conn.sslSocketFactory = sslContext.socketFactory
            conn.hostnameVerifier = HostnameVerifier { _, _ -> true }
        }
        return conn
    }
}
