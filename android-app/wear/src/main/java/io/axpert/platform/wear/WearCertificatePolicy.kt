package io.axpert.platform.wear

fun selectedCertificatePin(enabled: Boolean, raw: String, pinOrigin: String, origin: String): String? {
    if (!enabled) return null
    val pin = raw.replace(":", "").replace(" ", "").trim()
    require(pin.matches(Regex("[a-fA-F0-9]{64}"))) {
        "Tap Trust this server before enabling private certificates"
    }
    require(pinOrigin == origin) { "Verify the certificate again for this server" }
    return pin
}
