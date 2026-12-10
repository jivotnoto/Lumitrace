package io.axpert.platform.wear

import org.json.JSONObject

fun weatherDecision(data: JSONObject): String {
    val config = data.optJSONObject("config") ?: return "Forecast unavailable"
    if (!config.optBoolean("enabled")) return "Night schedule disabled"
    if (!config.optBoolean("weather_aware_enabled")) return "Weather gate off: follows schedule"
    val forecast = data.optJSONObject("runtime")?.optJSONObject("last_weather_check")
        ?: return "Waiting for forecast"
    val provider = if (config.optString("weather_provider", "wttr") == "open-meteo") "open-meteo" else "wttr.in"
    if (forecast.optString("provider") != provider) return "Waiting for selected provider"
    if (!forecast.optBoolean("available")) return "Forecast unavailable: ${if (forecast.optBoolean("proceed")) "charge" else "skip"} by policy"
    return if (forecast.optBoolean("should_charge")) "Forecast suggests night charging" else "Forecast suggests skipping charge"
}

fun chargingResult(result: JSONObject): String {
    if (result.optString("status") == "success") return "Commands accepted"
    val commands = result.optJSONArray("commands")
    val failures = (0 until (commands?.length() ?: 0)).mapNotNull { index ->
        commands?.optJSONObject(index)?.takeIf { it.optString("status") != "success" }
            ?.let { "${it.optString("command")}: ${it.optString("error", "failed")}" }
    }
    return "Partial failure. ${failures.joinToString("; ")}. Refresh before retrying."
}
