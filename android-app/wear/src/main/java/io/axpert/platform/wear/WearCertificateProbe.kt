package io.axpert.platform.wear

import java.net.URL
import java.security.MessageDigest
import java.security.cert.CertificateException
import java.security.cert.X509Certificate
import javax.net.ssl.HttpsURLConnection
import javax.net.ssl.SSLContext
import javax.net.ssl.TrustManager
import javax.net.ssl.X509TrustManager

data class ServerCertificate(val fingerprint: String, val issuer: String)

// Enrollment only: never attach credentials, cookies or a permissive global TLS policy.
// The certificate is not persisted until the user explicitly confirms trust.
fun probeServerCertificate(origin: String): ServerCertificate {
    val connection = URL(wearOrigin(origin)).openConnection() as HttpsURLConnection
    val manager = object : X509TrustManager {
        override fun getAcceptedIssuers(): Array<X509Certificate> = emptyArray()
        override fun checkClientTrusted(chain: Array<X509Certificate>, authType: String) {
            throw CertificateException("Client authentication is not supported")
        }
        override fun checkServerTrusted(chain: Array<X509Certificate>, authType: String) {
            (chain.firstOrNull() ?: throw CertificateException("Missing certificate")).checkValidity()
        }
    }
    val context = SSLContext.getInstance("TLS")
    context.init(null, arrayOf<TrustManager>(manager), null)
    connection.sslSocketFactory = context.socketFactory
    // Keep platform hostname verification. Only perform TLS connect, not an HTTP request.
    connection.instanceFollowRedirects = false
    connection.connectTimeout = 6000
    connection.readTimeout = 10000
    try {
        connection.connect()
        val leaf = connection.serverCertificates.first() as X509Certificate
        leaf.checkValidity()
        val fingerprint = MessageDigest.getInstance("SHA-256").digest(leaf.encoded)
            .joinToString("") { "%02x".format(it) }
        return ServerCertificate(fingerprint, leaf.issuerX500Principal.name)
    } finally {
        connection.disconnect()
    }
}
