package io.axpert.platform

import android.annotation.SuppressLint
import android.content.Context
import android.net.http.SslCertificate
import java.net.HttpURLConnection
import java.net.URL
import java.security.KeyStore
import java.security.MessageDigest
import java.security.cert.CertificateException
import java.security.cert.CertificateFactory
import java.security.cert.X509Certificate
import javax.net.ssl.HttpsURLConnection
import javax.net.ssl.SSLContext
import javax.net.ssl.SSLSocket
import javax.net.ssl.TrustManager
import javax.net.ssl.TrustManagerFactory
import javax.net.ssl.X509TrustManager

data class ServerCertificate(val sha256: String, val subject: String, val issuer: String)

private const val PIN_ORIGIN = "pinned_certificate_origin"
private const val PIN_SHA256 = "pinned_certificate_sha256"

fun certificateSha256(certificate: X509Certificate): String =
    MessageDigest.getInstance("SHA-256").digest(certificate.encoded)
        .joinToString(":") { "%02X".format(it) }

fun certificateSha256(certificate: SslCertificate?): String? = try {
    val state = SslCertificate.saveState(certificate ?: return null)
    val bytes = state.getByteArray("x509-certificate") ?: return null
    certificateSha256(CertificateFactory.getInstance("X.509")
        .generateCertificate(bytes.inputStream()) as X509Certificate)
} catch (_: Exception) { null }

fun savePinnedCertificate(context: Context, origin: String, sha256: String) {
    context.getSharedPreferences("axpert_platform_prefs", Context.MODE_PRIVATE).edit()
        .putString(PIN_ORIGIN, origin).putString(PIN_SHA256, sha256).apply()
}

fun isPinnedCertificate(context: Context, origin: String?, sha256: String?): Boolean {
    if (origin == null || sha256 == null) return false
    val prefs = context.getSharedPreferences("axpert_platform_prefs", Context.MODE_PRIVATE)
    return prefs.getString(PIN_ORIGIN, null) == origin &&
        prefs.getString(PIN_SHA256, null).equals(sha256, ignoreCase = true)
}

// This socket only retrieves a certificate for an explicit fingerprint confirmation dialog.
// It sends no credentials or application data and is never used for API traffic.
@SuppressLint("CustomX509TrustManager", "TrustAllX509TrustManager")
fun inspectUntrustedServerCertificate(urlValue: String): ServerCertificate {
    val url = URL(urlValue)
    require(url.protocol == "https") { "Certificate inspection requires HTTPS" }
    val context = SSLContext.getInstance("TLS")
    context.init(null, arrayOf<TrustManager>(object : X509TrustManager {
        override fun checkClientTrusted(chain: Array<X509Certificate>?, authType: String?) {}
        override fun checkServerTrusted(chain: Array<X509Certificate>?, authType: String?) {}
        override fun getAcceptedIssuers(): Array<X509Certificate> = emptyArray()
    }), java.security.SecureRandom())
    val port = if (url.port == -1) 443 else url.port
    val socket = context.socketFactory.createSocket(url.host, port) as SSLSocket
    socket.soTimeout = 8_000
    return socket.use {
        it.startHandshake()
        val cert = it.session.peerCertificates.first() as X509Certificate
        ServerCertificate(certificateSha256(cert), cert.subjectX500Principal.name, cert.issuerX500Principal.name)
    }
}

fun openTrustedConnection(context: Context, urlValue: String): HttpURLConnection {
    val origin = serverOrigin(urlValue) ?: error("Invalid server URL")
    val connection = URL(urlValue).openConnection() as HttpURLConnection
    require(connection is HttpsURLConnection) { "Use HTTPS for the Lumitrace server" }
    val prefs = context.getSharedPreferences("axpert_platform_prefs", Context.MODE_PRIVATE)
    val pin = prefs.getString(PIN_SHA256, null)
        ?.takeIf { prefs.getString(PIN_ORIGIN, null) == origin }
    if (pin != null) {
        val factory = TrustManagerFactory.getInstance(TrustManagerFactory.getDefaultAlgorithm())
        factory.init(null as KeyStore?)
        val platform = factory.trustManagers.filterIsInstance<X509TrustManager>().first()
        val manager = object : X509TrustManager {
            override fun checkClientTrusted(chain: Array<X509Certificate>, authType: String) =
                platform.checkClientTrusted(chain, authType)
            override fun checkServerTrusted(chain: Array<X509Certificate>, authType: String) {
                try { platform.checkServerTrusted(chain, authType); return } catch (_: CertificateException) {}
                val leaf = chain.firstOrNull() ?: throw CertificateException("Server sent no certificate")
                leaf.checkValidity()
                if (!certificateSha256(leaf).equals(pin, ignoreCase = true))
                    throw CertificateException("Server certificate does not match the saved fingerprint")
            }
            override fun getAcceptedIssuers(): Array<X509Certificate> = platform.acceptedIssuers
        }
        SSLContext.getInstance("TLS").apply { init(null, arrayOf<TrustManager>(manager), java.security.SecureRandom()) }
            .also { connection.sslSocketFactory = it.socketFactory }
    }
    connection.instanceFollowRedirects = false
    return connection
}
