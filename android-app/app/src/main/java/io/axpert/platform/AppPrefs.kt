package io.axpert.platform

import android.content.Context

private const val PREFERENCES_NAME = "axpert_platform_prefs"
private const val KEY_SERVER_URL = "server_url"
private const val KEY_USERNAME = "username"
private const val KEY_PASSWORD = "password"
private const val KEY_CONNECTION_VERIFIED = "connection_verified"

fun loadSavedServerUrl(context: Context): String? =
    context.getSharedPreferences(PREFERENCES_NAME, Context.MODE_PRIVATE).getString(KEY_SERVER_URL, null)

fun saveServerUrl(context: Context, serverUrl: String) {
    context.getSharedPreferences(PREFERENCES_NAME, Context.MODE_PRIVATE)
        .edit()
        .putString(KEY_SERVER_URL, serverUrl)
        .apply()
}

fun loadSavedCredentials(context: Context): Pair<String, String>? {
    val prefs = context.getSharedPreferences(PREFERENCES_NAME, Context.MODE_PRIVATE)
    val username = prefs.getString(KEY_USERNAME, null) ?: return null
    val password = prefs.getString(KEY_PASSWORD, null) ?: return null
    return Pair(username, password)
}

fun saveCredentials(context: Context, username: String, password: String) {
    context.getSharedPreferences(PREFERENCES_NAME, Context.MODE_PRIVATE)
        .edit()
        .putString(KEY_USERNAME, username)
        .putString(KEY_PASSWORD, password)
        .apply()
}

fun isConnectionVerified(context: Context): Boolean =
    context.getSharedPreferences(PREFERENCES_NAME, Context.MODE_PRIVATE)
        .getBoolean(KEY_CONNECTION_VERIFIED, false)

fun setConnectionVerified(context: Context, verified: Boolean) {
    context.getSharedPreferences(PREFERENCES_NAME, Context.MODE_PRIVATE)
        .edit()
        .putBoolean(KEY_CONNECTION_VERIFIED, verified)
        .apply()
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
    return withScheme.trimEnd('/') + "/"
}
