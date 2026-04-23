package io.axpert.platform

import android.app.AlarmManager
import android.app.PendingIntent
import android.appwidget.AppWidgetManager
import android.appwidget.AppWidgetProvider
import android.content.ComponentName
import android.content.Context
import android.content.Intent
import android.os.Build
import android.os.SystemClock
import android.widget.RemoteViews
import java.io.BufferedReader
import java.io.InputStreamReader
import java.net.ConnectException
import java.net.HttpURLConnection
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
import kotlin.concurrent.thread
import org.json.JSONObject

private enum class WidgetProfile {
    OVERVIEW,
    COMPACT,
    SOLAR,
    BATTERY,
}

private data class WidgetProviderSpec(
    val providerClass: Class<out LumitraceWidget>,
    val profile: WidgetProfile,
    val layoutId: Int,
    val requestCodeOffset: Int,
)

private data class WidgetTarget(
    val spec: WidgetProviderSpec,
    val appWidgetId: Int,
)

open class LumitraceWidget : AppWidgetProvider() {

    companion object {
        const val ACTION_REFRESH = "io.axpert.platform.WIDGET_REFRESH"
        private const val ACTION_PERIODIC_REFRESH = "io.axpert.platform.WIDGET_PERIODIC_REFRESH"
        private const val EXTRA_TARGET_WIDGET_ID = "io.axpert.platform.WIDGET_ID"
        private const val PERIODIC_REFRESH_REQUEST_CODE = 24_423
        private const val PERIODIC_REFRESH_INTERVAL_MS = 10_000L

        fun requestRefresh(context: Context, appWidgetId: Int? = null) {
            val intent = Intent(context.applicationContext, LumitraceWidget::class.java).apply {
                action = ACTION_REFRESH
                addFlags(Intent.FLAG_RECEIVER_FOREGROUND)
                if (appWidgetId != null) {
                    putExtra(EXTRA_TARGET_WIDGET_ID, appWidgetId)
                }
            }
            context.applicationContext.sendBroadcast(intent)
        }

        private fun providerSpecs(): List<WidgetProviderSpec> =
            listOf(
                WidgetProviderSpec(LumitraceWidget::class.java, WidgetProfile.OVERVIEW, R.layout.widget_layout, 0),
                WidgetProviderSpec(LumitraceCompactWidget::class.java, WidgetProfile.COMPACT, R.layout.widget_compact_layout, 20_000),
                WidgetProviderSpec(LumitraceSolarWidget::class.java, WidgetProfile.SOLAR, R.layout.widget_solar_layout, 30_000),
                WidgetProviderSpec(LumitraceBatteryWidget::class.java, WidgetProfile.BATTERY, R.layout.widget_battery_layout, 40_000),
            )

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

        private fun hasAnyWidget(context: Context): Boolean {
            val appContext = context.applicationContext
            val manager = AppWidgetManager.getInstance(appContext)
            return providerSpecs().any { spec ->
                manager.getAppWidgetIds(ComponentName(appContext, spec.providerClass)).isNotEmpty()
            }
        }

        private fun schedulePeriodicRefresh(context: Context) {
            val appContext = context.applicationContext
            val alarm = appContext.getSystemService(AlarmManager::class.java)
            val pendingIntent = periodicRefreshIntent(appContext)
            alarm.cancel(pendingIntent)
            if (!hasAnyWidget(appContext)) return

            val triggerAt = SystemClock.elapsedRealtime() + PERIODIC_REFRESH_INTERVAL_MS
            try {
                if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S && alarm.canScheduleExactAlarms()) {
                    alarm.setExactAndAllowWhileIdle(
                        AlarmManager.ELAPSED_REALTIME_WAKEUP,
                        triggerAt,
                        pendingIntent,
                    )
                } else if (Build.VERSION.SDK_INT < Build.VERSION_CODES.S) {
                    alarm.setExact(
                        AlarmManager.ELAPSED_REALTIME_WAKEUP,
                        triggerAt,
                        pendingIntent,
                    )
                } else if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.M) {
                    alarm.setAndAllowWhileIdle(
                        AlarmManager.ELAPSED_REALTIME_WAKEUP,
                        triggerAt,
                        pendingIntent,
                    )
                } else {
                    alarm.set(
                        AlarmManager.ELAPSED_REALTIME_WAKEUP,
                        triggerAt,
                        pendingIntent,
                    )
                }
            } catch (_: SecurityException) {
                if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.M) {
                    alarm.setAndAllowWhileIdle(
                        AlarmManager.ELAPSED_REALTIME_WAKEUP,
                        triggerAt,
                        pendingIntent,
                    )
                } else {
                    alarm.set(
                        AlarmManager.ELAPSED_REALTIME_WAKEUP,
                        triggerAt,
                        pendingIntent,
                    )
                }
            }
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
            val appContext = context.applicationContext
            val manager = AppWidgetManager.getInstance(appContext)
            val targets = resolveTargets(appContext, manager, intent)
            schedulePeriodicRefresh(appContext)
            thread {
                try {
                    if (targets.isNotEmpty()) {
                        for (target in targets) {
                            renderWidget(appContext, manager, target, result = null)
                        }
                        val result = fetchInverterData(appContext)
                        for (target in targets) {
                            renderWidget(appContext, manager, target, result)
                        }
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
        // Handled in onReceive with goAsync() for proper lifecycle.
    }

    override fun onEnabled(context: Context) {
        super.onEnabled(context)
        schedulePeriodicRefresh(context)
        requestRefresh(context)
    }

    override fun onDisabled(context: Context) {
        super.onDisabled(context)
        if (!hasAnyWidget(context)) {
            cancelPeriodicRefresh(context)
        }
    }

    private fun resolveTargets(
        context: Context,
        appWidgetManager: AppWidgetManager,
        intent: Intent,
    ): List<WidgetTarget> {
        val specs = providerSpecs()
        val targetId = intent.getIntExtra(EXTRA_TARGET_WIDGET_ID, AppWidgetManager.INVALID_APPWIDGET_ID)
        if (targetId != AppWidgetManager.INVALID_APPWIDGET_ID) {
            return specs.mapNotNull { spec ->
                val ids = appWidgetManager.getAppWidgetIds(ComponentName(context, spec.providerClass))
                if (targetId in ids) WidgetTarget(spec, targetId) else null
            }
        }

        if (intent.action == AppWidgetManager.ACTION_APPWIDGET_UPDATE) {
            val currentSpec = specs.firstOrNull { it.providerClass == javaClass } ?: specs.first()
            val ids = (intent.getIntArrayExtra(AppWidgetManager.EXTRA_APPWIDGET_IDS) ?: intArrayOf())
                .takeIf { it.isNotEmpty() }
                ?: appWidgetManager.getAppWidgetIds(ComponentName(context, currentSpec.providerClass))
            return ids.map { WidgetTarget(currentSpec, it) }
        }

        return specs.flatMap { spec ->
            appWidgetManager
                .getAppWidgetIds(ComponentName(context, spec.providerClass))
                .map { WidgetTarget(spec, it) }
        }
    }

    private fun renderWidget(
        context: Context,
        appWidgetManager: AppWidgetManager,
        target: WidgetTarget,
        result: WidgetFetchResult?,
    ) {
        val views = RemoteViews(context.packageName, target.spec.layoutId)
        bindWidgetActions(context, views, target)

        if (result == null) {
            views.setTextViewText(R.id.widget_status_line, "Refreshing...")
        } else {
            val data = result.snapshot
            if (data != null) {
                applySnapshot(views, target.spec.profile, data)
                views.setTextViewText(R.id.widget_status_line, buildStatusLine(data))
            } else {
                applyUnavailable(views, target.spec.profile)
                views.setTextViewText(R.id.widget_status_line, result.message)
            }
        }

        appWidgetManager.updateAppWidget(target.appWidgetId, views)
    }

    private fun bindWidgetActions(context: Context, views: RemoteViews, target: WidgetTarget) {
        val launchIntent = Intent(context, MainActivity::class.java).apply {
            flags = Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_CLEAR_TOP
        }
        val launchPending = PendingIntent.getActivity(
            context,
            target.appWidgetId,
            launchIntent,
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE,
        )
        views.setOnClickPendingIntent(R.id.widget_root, launchPending)

        val refreshIntent = Intent(context, target.spec.providerClass).apply {
            action = ACTION_REFRESH
            addFlags(Intent.FLAG_RECEIVER_FOREGROUND)
            putExtra(EXTRA_TARGET_WIDGET_ID, target.appWidgetId)
        }
        val refreshPending = PendingIntent.getBroadcast(
            context,
            target.appWidgetId + target.spec.requestCodeOffset,
            refreshIntent,
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE,
        )
        views.setOnClickPendingIntent(R.id.widget_refresh_btn, refreshPending)
    }

    private fun applySnapshot(views: RemoteViews, profile: WidgetProfile, data: InverterSnapshot) {
        when (profile) {
            WidgetProfile.OVERVIEW,
            WidgetProfile.COMPACT -> {
                views.setTextViewText(R.id.widget_pv_value, formatWatts(data.pvPower))
                views.setTextViewText(R.id.widget_load_value, formatWatts(data.loadPower))
                views.setTextViewText(R.id.widget_battery_value, "${data.batterySoc}%")
                views.setTextViewText(R.id.widget_grid_value, formatWatts(data.gridPower))
            }
            WidgetProfile.SOLAR -> {
                views.setTextViewText(R.id.widget_pv_value, formatWatts(data.pvPower))
                views.setTextViewText(R.id.widget_pv1_value, formatWatts(data.pv1Power))
                views.setTextViewText(R.id.widget_pv2_value, formatWatts(data.pv2Power))
                views.setTextViewText(R.id.widget_load_value, formatWatts(data.loadPower))
            }
            WidgetProfile.BATTERY -> {
                views.setTextViewText(R.id.widget_battery_value, "${data.batterySoc}%")
                views.setTextViewText(R.id.widget_battery_power_value, formatBatteryPower(data))
                views.setTextViewText(
                    R.id.widget_battery_voltage_value,
                    data.batteryVoltage?.let { String.format(Locale.US, "%.1f V", it) } ?: "--",
                )
                views.setTextViewText(R.id.widget_grid_value, formatWatts(data.gridPower))
            }
        }
    }

    private fun applyUnavailable(views: RemoteViews, profile: WidgetProfile) {
        when (profile) {
            WidgetProfile.OVERVIEW,
            WidgetProfile.COMPACT -> {
                views.setTextViewText(R.id.widget_pv_value, "--")
                views.setTextViewText(R.id.widget_load_value, "--")
                views.setTextViewText(R.id.widget_battery_value, "--")
                views.setTextViewText(R.id.widget_grid_value, "--")
            }
            WidgetProfile.SOLAR -> {
                views.setTextViewText(R.id.widget_pv_value, "--")
                views.setTextViewText(R.id.widget_pv1_value, "--")
                views.setTextViewText(R.id.widget_pv2_value, "--")
                views.setTextViewText(R.id.widget_load_value, "--")
            }
            WidgetProfile.BATTERY -> {
                views.setTextViewText(R.id.widget_battery_value, "--")
                views.setTextViewText(R.id.widget_battery_power_value, "--")
                views.setTextViewText(R.id.widget_battery_voltage_value, "--")
                views.setTextViewText(R.id.widget_grid_value, "--")
            }
        }
    }

    private data class InverterSnapshot(
        val pvPower: Int,
        val pv1Power: Int,
        val pv2Power: Int,
        val loadPower: Int,
        val batterySoc: Int,
        val batteryChargePower: Int,
        val batteryDischargePower: Int,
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
            val pv1Power = metrics.optDouble(
                "pv_power",
                metrics.optDouble("pv1_input_power", 0.0),
            ).toInt()
            val pv2Power = metrics.optDouble(
                "pv2_power",
                metrics.optDouble("pv2_charging_power", 0.0),
            ).toInt()
            val pvTotalPower = metrics.optDouble("pv_total_power", (pv1Power + pv2Power).toDouble()).toInt()
            WidgetFetchResult(
                snapshot = InverterSnapshot(
                    pvPower = pvTotalPower,
                    pv1Power = pv1Power,
                    pv2Power = pv2Power,
                    loadPower = metrics.optDouble("ac_output_active_power", metrics.optDouble("output_active_power", 0.0)).toInt(),
                    batterySoc = metrics.optInt("battery_capacity", 0),
                    batteryChargePower = metrics.optDouble("battery_charge_power", 0.0).toInt(),
                    batteryDischargePower = metrics.optDouble("battery_discharge_power", 0.0).toInt(),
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

    private fun formatWatts(value: Int): String =
        if (kotlin.math.abs(value) >= 1000) {
            String.format(Locale.US, "%.1f kW", value / 1000.0)
        } else {
            "$value W"
        }

    private fun formatBatteryPower(data: InverterSnapshot): String =
        when {
            data.batteryChargePower > 0 -> "Charging ${formatWatts(data.batteryChargePower)}"
            data.batteryDischargePower > 0 -> "Using ${formatWatts(data.batteryDischargePower)}"
            else -> "Idle"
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

class LumitraceCompactWidget : LumitraceWidget()

class LumitraceSolarWidget : LumitraceWidget()

class LumitraceBatteryWidget : LumitraceWidget()
