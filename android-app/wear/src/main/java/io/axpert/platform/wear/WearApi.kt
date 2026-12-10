package io.axpert.platform.wear

import android.content.Context
import java.net.URI
import java.net.URL
import java.net.URLEncoder
import java.security.KeyStore
import java.security.MessageDigest
import java.security.cert.CertificateException
import java.security.cert.X509Certificate
import javax.net.ssl.HttpsURLConnection
import javax.net.ssl.SSLContext
import javax.net.ssl.TrustManager
import javax.net.ssl.TrustManagerFactory
import javax.net.ssl.X509TrustManager
import org.json.JSONObject

fun wearOrigin(raw: String): String {
    val uri = URI(if (raw.contains("://")) raw.trim() else "https://${raw.trim()}")
    require(uri.scheme.equals("https", true) && !uri.host.isNullOrBlank() && uri.userInfo == null &&
        uri.rawQuery == null && uri.rawFragment == null && (uri.path.isNullOrEmpty() || uri.path == "/") &&
        (uri.port == -1 || uri.port in 1..65535)) { "Use an HTTPS server URL without a path" }
    return "https://${uri.host.lowercase()}${if (uri.port == -1 || uri.port == 443) "" else ":${uri.port}"}"
}

class WearApi(private val context: Context, private val base: String) {
    private val prefs = context.getSharedPreferences("lumitrace_wear_prefs", Context.MODE_PRIVATE)
    private var cookie = SecurePreferences.load(context, "session_cookie")?.takeIf { it.isNotBlank() }

    private fun connection(path: String): HttpsURLConnection {
        val conn = URL(base + path).openConnection() as HttpsURLConnection
        conn.instanceFollowRedirects = false
        conn.connectTimeout = 6000
        conn.readTimeout = 12000
        val savedPin = prefs.getString("certificate_pin", "").orEmpty()
        val pin = selectedCertificatePin(
            prefs.getBoolean("allow_private_certificate", savedPin.isNotBlank()),
            savedPin, prefs.getString("pin_origin", "").orEmpty(), base,
        )
        if (pin != null) {
            val factory = TrustManagerFactory.getInstance(TrustManagerFactory.getDefaultAlgorithm())
            factory.init(null as KeyStore?)
            val platform = factory.trustManagers.filterIsInstance<X509TrustManager>().first()
            val manager = object : X509TrustManager {
                override fun getAcceptedIssuers(): Array<X509Certificate> = platform.acceptedIssuers
                override fun checkClientTrusted(chain: Array<X509Certificate>, authType: String) = platform.checkClientTrusted(chain, authType)
                override fun checkServerTrusted(chain: Array<X509Certificate>, authType: String) {
                    val leaf = chain.firstOrNull() ?: throw CertificateException("Missing certificate")
                    leaf.checkValidity()
                    val digest = MessageDigest.getInstance("SHA-256").digest(leaf.encoded).joinToString("") { "%02x".format(it) }
                    if (!digest.equals(pin, true)) throw CertificateException("Certificate fingerprint changed")
                }
            }
            val ssl = SSLContext.getInstance("TLS")
            ssl.init(null, arrayOf<TrustManager>(manager), null)
            conn.sslSocketFactory = ssl.socketFactory
            // Keep Android's hostname verification, including when a pin is present.
        }
        return conn
    }

    private fun exchange(path: String, method: String = "GET", body: String? = null, form: Boolean = false): Pair<Int, JSONObject> {
        val conn = connection(path)
        try {
            conn.requestMethod = method
            if (path.startsWith("/api/v1/wear/charging/")) conn.readTimeout = 45000
            cookie?.let { conn.setRequestProperty("Cookie", it) }
            if (body != null) {
                conn.setRequestProperty("Content-Type", if (form) "application/x-www-form-urlencoded" else "application/json")
                if (!form) conn.setRequestProperty("X-Wear-Confirmation", "confirmed")
                val bytes = body.toByteArray(Charsets.UTF_8)
                conn.doOutput = true
                conn.setFixedLengthStreamingMode(bytes.size)
                conn.outputStream.use { it.write(bytes) }
            }
            val code = conn.responseCode
            val stream = if (code in 200..299) conn.inputStream else conn.errorStream
            val raw = stream?.bufferedReader()?.use { it.readText() }.orEmpty()
            if (path == "/api/v1/auth/login" && code == 200) {
                cookie = conn.headerFields.entries.filter { it.key.equals("Set-Cookie", true) }
                    .flatMap { it.value }.joinToString("; ") { it.substringBefore(';') }.takeIf { it.isNotBlank() }
                if (prefs.getString("server_url", null)?.trimEnd('/') == base) {
                    cookie?.let { SecurePreferences.save(context, "session_cookie", it) }
                }
            }
            return code to (if (raw.isBlank()) JSONObject() else JSONObject(raw))
        } finally { conn.disconnect() }
    }

    private fun login() {
        val username = prefs.getString("username", "").orEmpty()
        val password = SecurePreferences.load(context, "password").orEmpty()
        require(username.isNotBlank() && password.isNotEmpty()) { "Sign in from Settings" }
        val body = "username=${URLEncoder.encode(username, "UTF-8")}&password=${URLEncoder.encode(password, "UTF-8")}"
        cookie = null
        val (code, _) = exchange("/api/v1/auth/login", "POST", body, true)
        check(code == 200 && cookie != null) { "Login failed. Check Settings." }
    }

    fun get(path: String): JSONObject {
        if (cookie == null && !prefs.getString("username", "").isNullOrBlank()) login()
        var result = exchange(path)
        if (result.first == 401 || result.first == 403) {
            login()
            result = exchange(path)
        }
        check(result.first == 200) { "HTTP ${result.first}: ${result.second.optString("detail", "Request failed")}" }
        return result.second
    }

    fun charge(action: String): JSONObject {
        require(action == "start" || action == "stop")
        // Validate the current session before the write; never retry the write itself.
        check(get("/api/v1/users/me").optString("role") == "admin") { "Admin login required" }
        val (code, result) = exchange("/api/v1/wear/charging/$action", "POST", JSONObject().put("confirm", action).toString())
        check(code == 200) { result.optString("detail", "HTTP $code. Refresh before trying again.") }
        return result
    }
}
