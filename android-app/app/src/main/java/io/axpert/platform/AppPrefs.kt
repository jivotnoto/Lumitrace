package io.axpert.platform

import android.content.Context

private const val PREFERENCES_NAME = "axpert_platform_prefs"
private const val KEY_SERVER_URL = "server_url"

fun loadSavedServerUrl(context: Context): String? =
    context.getSharedPreferences(PREFERENCES_NAME, Context.MODE_PRIVATE).getString(KEY_SERVER_URL, null)

fun saveServerUrl(context: Context, serverUrl: String) {
    context.getSharedPreferences(PREFERENCES_NAME, Context.MODE_PRIVATE)
        .edit()
        .putString(KEY_SERVER_URL, serverUrl)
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
