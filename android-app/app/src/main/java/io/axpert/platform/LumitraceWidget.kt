package io.axpert.platform

import android.app.PendingIntent
import android.appwidget.AppWidgetManager
import android.appwidget.AppWidgetProvider
import android.content.ComponentName
import android.content.Context
import android.content.Intent
import android.widget.RemoteViews
import java.io.BufferedReader
import java.io.InputStreamReader
import java.net.HttpURLConnection
import java.net.URL
import java.security.cert.X509Certificate
import javax.net.ssl.HttpsURLConnection
import javax.net.ssl.SSLContext
import javax.net.ssl.TrustManager
import javax.net.ssl.X509TrustManager
import org.json.JSONObject
import kotlin.concurrent.thread

class LumitraceWidget : AppWidgetProvider() {

    companion object {
        const val ACTION_REFRESH = "io.axpert.platform.WIDGET_REFRESH"
    }

    override fun onUpdate(context: Context, appWidgetManager: AppWidgetManager, appWidgetIds: IntArray) {
        for (appWidgetId in appWidgetIds) {
            updateWidget(context, appWidgetManager, appWidgetId)
        }
    }

    override fun onReceive(context: Context, intent: Intent) {
        super.onReceive(context, intent)
        if (intent.action == ACTION_REFRESH) {
            val mgr = AppWidgetManager.getInstance(context)
            val ids = mgr.getAppWidgetIds(ComponentName(context, LumitraceWidget::class.java))
            for (id in ids) {
                updateWidget(context, mgr, id)
            }
        }
    }

    private fun updateWidget(context: Context, appWidgetManager: AppWidgetManager, appWidgetId: Int) {
        val views = RemoteViews(context.packageName, R.layout.widget_layout)

        // Tap anywhere on the widget → open app
        val launchIntent = Intent(context, MainActivity::class.java).apply {
            flags = Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_CLEAR_TOP
        }
        val launchPending = PendingIntent.getActivity(
            context, 0, launchIntent, PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE
        )
        views.setOnClickPendingIntent(R.id.widget_root, launchPending)

        // Refresh button
        val refreshIntent = Intent(context, LumitraceWidget::class.java).apply {
            action = ACTION_REFRESH
        }
        val refreshPending = PendingIntent.getBroadcast(
            context, 1, refreshIntent, PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE
        )
        views.setOnClickPendingIntent(R.id.widget_refresh_btn, refreshPending)

        // Show loading state initially
        views.setTextViewText(R.id.widget_pv_value, "…")
        views.setTextViewText(R.id.widget_load_value, "…")
        views.setTextViewText(R.id.widget_battery_value, "…")
        views.setTextViewText(R.id.widget_grid_value, "…")
        appWidgetManager.updateAppWidget(appWidgetId, views)

        // Fetch data in background
        thread {
            val data = fetchInverterData(context)
            if (data != null) {
                views.setTextViewText(R.id.widget_pv_value, "${data.pvPower} W")
                views.setTextViewText(R.id.widget_load_value, "${data.loadPower} W")
                views.setTextViewText(R.id.widget_battery_value, "${data.batterySoc}%")
                views.setTextViewText(R.id.widget_grid_value, "${data.gridPower} W")
            } else {
                views.setTextViewText(R.id.widget_pv_value, "--")
                views.setTextViewText(R.id.widget_load_value, "--")
                views.setTextViewText(R.id.widget_battery_value, "--")
                views.setTextViewText(R.id.widget_grid_value, "--")
            }
            appWidgetManager.updateAppWidget(appWidgetId, views)
        }
    }

    private data class InverterSnapshot(
        val pvPower: Int,
        val loadPower: Int,
        val batterySoc: Int,
        val gridPower: Int,
    )

    private fun fetchInverterData(context: Context): InverterSnapshot? {
        val serverUrl = loadSavedServerUrl(context) ?: return null
        val creds = loadSavedCredentials(context)
        val baseUrl = serverUrl.trimEnd('/')

        return try {
            // Trust self-signed certs (same policy as the WebView)
            val trustAll = arrayOf<TrustManager>(object : X509TrustManager {
                override fun checkClientTrusted(chain: Array<out X509Certificate>?, authType: String?) {}
                override fun checkServerTrusted(chain: Array<out X509Certificate>?, authType: String?) {}
                override fun getAcceptedIssuers(): Array<X509Certificate> = arrayOf()
            })
            val sslContext = SSLContext.getInstance("TLS")
            sslContext.init(null, trustAll, java.security.SecureRandom())

            // Login first if credentials are available
            var sessionCookie: String? = null
            if (creds != null) {
                val loginUrl = URL("$baseUrl/api/v1/auth/login")
                val loginConn = (loginUrl.openConnection() as HttpURLConnection).apply {
                    if (this is HttpsURLConnection) {
                        sslSocketFactory = sslContext.socketFactory
                        hostnameVerifier = javax.net.ssl.HostnameVerifier { _, _ -> true }
                    }
                    requestMethod = "POST"
                    setRequestProperty("Content-Type", "application/x-www-form-urlencoded")
                    doOutput = true
                    connectTimeout = 5000
                    readTimeout = 5000
                }
                val body = "username=${java.net.URLEncoder.encode(creds.first, "UTF-8")}&password=${java.net.URLEncoder.encode(creds.second, "UTF-8")}"
                loginConn.outputStream.use { it.write(body.toByteArray()) }
                if (loginConn.responseCode == 200) {
                    sessionCookie = loginConn.headerFields["Set-Cookie"]
                        ?.joinToString("; ") { it.split(";")[0] }
                }
                loginConn.disconnect()
            }

            // Fetch current inverter data
            val dataUrl = URL("$baseUrl/api/v1/inverter/current")
            val dataConn = (dataUrl.openConnection() as HttpURLConnection).apply {
                if (this is HttpsURLConnection) {
                    sslSocketFactory = sslContext.socketFactory
                    hostnameVerifier = javax.net.ssl.HostnameVerifier { _, _ -> true }
                }
                requestMethod = "GET"
                connectTimeout = 5000
                readTimeout = 5000
                if (sessionCookie != null) {
                    setRequestProperty("Cookie", sessionCookie)
                }
            }

            if (dataConn.responseCode != 200) {
                dataConn.disconnect()
                return null
            }

            val json = BufferedReader(InputStreamReader(dataConn.inputStream)).use { it.readText() }
            dataConn.disconnect()

            val obj = JSONObject(json)
            InverterSnapshot(
                pvPower = obj.optInt("pv_total_power", obj.optInt("pv1_input_power", 0)),
                loadPower = obj.optInt("output_active_power", 0),
                batterySoc = obj.optInt("battery_capacity", 0),
                gridPower = obj.optInt("grid_power", 0),
            )
        } catch (_: Exception) {
            null
        }
    }
}
