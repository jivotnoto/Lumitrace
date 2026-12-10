package io.axpert.platform

import android.content.Context

private const val PREFERENCES_NAME = "axpert_platform_prefs"
private const val KEY_SERVER_URL = "server_url"
private const val KEY_USERNAME = "username"
private const val KEY_PASSWORD = "password"

fun loadSavedServerUrl(context: Context): String? =
    context.getSharedPreferences(PREFERENCES_NAME, Context.MODE_PRIVATE).getString(KEY_SERVER_URL, null)

fun saveServerUrl(context: Context, serverUrl: String) {
    if (serverOrigin(loadSavedServerUrl(context)) != serverOrigin(serverUrl)) clearWidgetSessionCookie(context)
    context.getSharedPreferences(PREFERENCES_NAME, Context.MODE_PRIVATE)
        .edit()
        .putString(KEY_SERVER_URL, serverUrl)
        .apply()
}

fun loadSavedCredentials(context: Context): Pair<String, String>? {
    val prefs = context.getSharedPreferences(PREFERENCES_NAME, Context.MODE_PRIVATE)
    val username = prefs.getString(KEY_USERNAME, null) ?: return null
    val password = SecurePreferences.load(context, KEY_PASSWORD) ?: return null
    return Pair(username, password)
}

fun saveCredentials(context: Context, username: String, password: String) {
    SecurePreferences.save(context, KEY_PASSWORD, password)
    clearWidgetSessionCookie(context)
    context.getSharedPreferences(PREFERENCES_NAME, Context.MODE_PRIVATE)
        .edit()
        .putString(KEY_USERNAME, username)
        .apply()
}

fun loadWidgetRefreshMinutes(context: Context): Int =
    context.getSharedPreferences(PREFERENCES_NAME, Context.MODE_PRIVATE).getInt("widget_refresh_minutes", 15)
        .takeIf { it in listOf(5, 15, 30, 60) } ?: 15

fun saveWidgetRefreshMinutes(context: Context, minutes: Int) {
    require(minutes in listOf(5, 15, 30, 60))
    context.getSharedPreferences(PREFERENCES_NAME, Context.MODE_PRIVATE).edit()
        .putInt("widget_refresh_minutes", minutes).apply()
}

fun normalizeServerUrl(rawValue: String): String? {
    val trimmed = rawValue.trim()
    if (trimmed.isBlank()) {
        return null
    }
    val withScheme = when {
        trimmed.startsWith("http://", ignoreCase = true) -> trimmed
        trimmed.startsWith("https://", ignoreCase = true) -> trimmed
        trimmed.contains(":8000") -> "http://$trimmed"
        else -> "https://$trimmed"
    }
    if (serverOrigin(withScheme) == null) return null
    return withScheme.trimEnd('/') + "/"
}

fun serverOrigin(value: String?): String? = try {
    val uri = java.net.URI(value ?: "")
    val scheme = uri.scheme?.lowercase()
    val host = uri.host?.lowercase()
    if (scheme !in listOf("http", "https") || host.isNullOrBlank() || uri.userInfo != null || uri.port !in -1..65535) null
    else {
        val defaultPort = if (scheme == "https") 443 else 80
        "$scheme://$host" + if (uri.port == -1 || uri.port == defaultPort) "" else ":${uri.port}"
    }
} catch (_: Exception) { null }

private const val KEY_WIDGET_SESSION_COOKIE = "widget_session_cookie"

fun loadWidgetSessionCookie(context: Context): String? =
    SecurePreferences.load(context, KEY_WIDGET_SESSION_COOKIE)

fun saveWidgetSessionCookie(context: Context, cookie: String) {
    SecurePreferences.save(context, KEY_WIDGET_SESSION_COOKIE, cookie)
}

fun clearWidgetSessionCookie(context: Context) {
    context.getSharedPreferences(PREFERENCES_NAME, Context.MODE_PRIVATE)
        .edit()
        .remove(KEY_WIDGET_SESSION_COOKIE)
        .remove("secure_$KEY_WIDGET_SESSION_COOKIE")
        .apply()
}
