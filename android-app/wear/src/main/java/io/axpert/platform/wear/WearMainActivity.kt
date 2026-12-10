package io.axpert.platform.wear

import android.app.AlertDialog
import android.content.Intent
import android.graphics.Color
import android.graphics.drawable.GradientDrawable
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.os.SystemClock
import android.view.InputDevice
import android.view.MotionEvent
import android.view.ViewConfiguration
import android.widget.Button
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.TextView
import androidx.fragment.app.FragmentActivity
import java.time.OffsetDateTime
import java.time.ZoneId
import java.time.format.DateTimeFormatter
import java.util.Locale
import java.util.concurrent.Executors
import org.json.JSONObject

class WearMainActivity : FragmentActivity() {
    private val handler = Handler(Looper.getMainLooper())
    private val executor = Executors.newSingleThreadExecutor()
    private var active = false
    private var busy = false
    private var admin = false
    private var generation = 0
    private var api: WearApi? = null
    private var origin: String? = null
    private var forecastAt = 0L
    private var automation: JSONObject? = null
    private var dialog: AlertDialog? = null
    private lateinit var content: LinearLayout
    private lateinit var live: TextView
    private lateinit var status: TextView
    private lateinit var forecast: TextView
    private lateinit var outcome: TextView
    private lateinit var start: Button
    private lateinit var stop: Button
    private lateinit var refresh: Button
    private lateinit var settingsButton: Button
    private val tick = object : Runnable {
        override fun run() { fetch(); if (active) handler.postDelayed(this, 10_000) }
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        val scroll = ScrollView(this).apply { isVerticalScrollBarEnabled = true; isFocusableInTouchMode = true }
        content = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            val side = (resources.displayMetrics.widthPixels * 0.12f).toInt()
            val ends = (resources.displayMetrics.heightPixels * 0.18f).toInt()
            setPadding(side, ends, side, ends)
        }
        scroll.addView(content); scroll.setBackgroundColor(Color.BLACK); setContentView(scroll)
        label("LUMITRACE", 14, Color.rgb(100, 220, 195))
        live = label("Waiting for inverter", 19); status = label("Connecting...", 12)
        refresh = button("Refresh") { forecastAt = 0; fetch() }
        label("NIGHT FORECAST", 13, Color.rgb(100, 220, 195)); forecast = label("Waiting for forecast", 14)
        label("CHARGING", 13, Color.rgb(100, 220, 195))
        start = button("Start charging") { confirm("start") }
        stop = button("Stop grid charging") { confirm("stop") }
        outcome = label("Admin login required for controls", 12)
        settingsButton = button("Settings") { startActivity(Intent(this, WearSettingsActivity::class.java)) }
        scroll.setOnGenericMotionListener { _, event ->
            if (event.action == MotionEvent.ACTION_SCROLL && event.isFromSource(InputDevice.SOURCE_ROTARY_ENCODER)) {
                scroll.smoothScrollBy(0, (-event.getAxisValue(MotionEvent.AXIS_SCROLL) * ViewConfiguration.get(this).scaledVerticalScrollFactor).toInt()); true
            } else false
        }
        scroll.requestFocus(); controls()
    }

    private fun label(value: String, size: Int, color: Int = Color.WHITE): TextView = TextView(this).apply {
        text = value; textSize = size.toFloat(); setTextColor(color); setPadding(0, 8, 0, 12); content.addView(this)
    }
    private fun button(title: String, action: () -> Unit): Button = Button(this).apply {
        text = title; textSize = 13f; isAllCaps = false; setTextColor(Color.WHITE)
        minHeight = (48 * resources.displayMetrics.density).toInt()
        background = GradientDrawable().apply { setColor(Color.rgb(20, 43, 50)); cornerRadius = 30f }
        content.addView(this, LinearLayout.LayoutParams(-1, -2).apply { bottomMargin = 8 }); setOnClickListener { action() }
    }
    override fun onResume() {
        super.onResume(); active = true
        val saved = getSharedPreferences("lumitrace_wear_prefs", MODE_PRIVATE).getString("server_url", null)
        // Recreate the client after settings so old cookies/credentials cannot linger.
        if (origin != saved) {
            live.text = "Waiting for inverter"; forecast.text = "Waiting for forecast"; automation = null
        }
        origin = saved; api = null; admin = false; forecastAt = 0
        handler.post(tick)
    }
    override fun onPause() {
        active = false; generation++; handler.removeCallbacks(tick); dialog?.dismiss(); dialog = null; super.onPause()
    }
    override fun onDestroy() { executor.shutdown(); super.onDestroy() }
    private fun controls() {
        start.isEnabled = active && admin && !busy; stop.isEnabled = active && admin && !busy; refresh.isEnabled = !busy
        settingsButton.isEnabled = !busy
    }
    private fun fetch() {
        if (!active || busy || dialog?.isShowing == true) return
        val base = try { wearOrigin(origin.orEmpty()) } catch (_: Exception) {
            status.text = "Set your HTTPS server in Settings"; admin = false; controls(); return
        }
        val service = api ?: WearApi(applicationContext, base).also { api = it }
        busy = true; controls(); val current = generation
        val updateWeather = forecastAt == 0L || SystemClock.elapsedRealtime() - forecastAt >= 60_000
        executor.execute {
            try {
                val snapshot = service.get("/api/v1/inverter/current")
                val weather = if (updateWeather) runCatching { service.get("/api/v1/automation/night-tariff") } else null
                val role = runCatching { service.get("/api/v1/users/me").optString("role") }.getOrDefault("guest")
                handler.post { if (active && current == generation) {
                    render(snapshot); admin = role == "admin"
                    weather?.onSuccess { automation = it; forecastAt = SystemClock.elapsedRealtime(); renderForecast(it) }
                        ?.onFailure { forecast.text = "Forecast connection failed. Tap Refresh." }
                    if (!admin) outcome.text = "Read-only. Sign in as admin in Settings."
                    else if (outcome.text.toString().contains("login", true) || outcome.text.toString().startsWith("Read-only")) outcome.text = "Admin connected. Confirm each action; no extra PIN."
                } }
            } catch (error: Exception) {
                handler.post { if (active && current == generation) { admin = false; status.text = "Offline / last reading retained\n${error.message}" } }
            } finally { handler.post { busy = false; controls() } }
        }
    }
    private fun render(snapshot: JSONObject) {
        val metrics = snapshot.optJSONObject("metrics") ?: JSONObject()
        fun watts(key: String): String = metrics.optDouble(key, Double.NaN).let {
            if (!it.isFinite()) "--" else if (kotlin.math.abs(it) >= 1000) String.format(Locale.US, "%.1f kW", it / 1000) else "${it.toInt()} W"
        }
        val soc = metrics.optDouble("battery_capacity", Double.NaN)
        val socText = if (soc.isFinite()) String.format(Locale.US, "%.1f%%", soc) else "--"
        live.text = "Battery  $socText\nSolar  ${watts("pv_total_power")}\nLoad  ${watts("ac_output_active_power")}\nGrid  ${watts("grid_power")}"
        status.text = "${if (snapshot.optBoolean("stale")) "STALE" else "Updated"} ${localTime(snapshot.optString("collected_at"))}\n10s foreground refresh"
    }
    private fun localTime(value: String): String = try {
        OffsetDateTime.parse(value).atZoneSameInstant(ZoneId.systemDefault()).format(DateTimeFormatter.ofPattern("MMM d HH:mm"))
    } catch (_: Exception) { "unknown" }
    private fun renderForecast(data: JSONObject) {
        val runtime = data.optJSONObject("runtime") ?: JSONObject()
        val latest = runtime.optJSONObject("last_weather_check") ?: JSONObject()
        forecast.text = "${weatherDecision(data)}\n${latest.optString("provider", "--")} / ${latest.optString("target_date", "--")}\nChecked ${localTime(latest.optString("checked_at_utc"))}\nNext trigger ${runtime.optString("active_night_trigger_time", "--")}\n${latest.optJSONArray("reasons")?.optString(0).orEmpty()}\nPreview, not charging status."
    }
    private fun confirm(action: String) {
        if (!admin || busy || !active) return
        val current = automation?.optJSONObject("runtime")?.optString("night_ac_charging_command", "") ?: ""
        val message = if (action == "start") "Apply saved night settings now ($current), bypassing the weather decision."
            else "Switch to battery-first output and solar-only charging. Solar charging may continue; the night schedule stays enabled."
        dialog = AlertDialog.Builder(this).setTitle(if (action == "start") "Start charging?" else "Stop grid charging?")
            .setMessage(message).setNegativeButton("Cancel", null).setPositiveButton("Confirm") { _, _ -> perform(action) }.show()
    }
    private fun perform(action: String) {
        val service = api ?: return
        if (busy || !active || !admin) return
        busy = true; controls(); outcome.text = "Sending once..."
        executor.execute {
            val message = try { chargingResult(service.charge(action)) }
                catch (error: Exception) { "Not confirmed: ${error.message}. Refresh and check execution log before retrying." }
            handler.post { outcome.text = message; busy = false; forecastAt = 0; controls(); if (active) fetch() }
        }
    }
}
