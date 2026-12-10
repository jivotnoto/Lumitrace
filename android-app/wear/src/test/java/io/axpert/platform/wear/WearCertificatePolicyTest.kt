package io.axpert.platform.wear

import org.junit.Assert.*
import org.junit.Test

class WearCertificatePolicyTest {
    private val origin = "https://volmon:8443"
    private val pin = "ab".repeat(32)

    @Test fun disabledUsesPlatformTrustEvenWithSavedPin() {
        assertNull(selectedCertificatePin(false, pin, origin, origin))
    }
    @Test fun enabledRequiresValidPinAndSameOrigin() {
        assertEquals(pin, selectedCertificatePin(true, pin, origin, origin))
        assertThrows(IllegalArgumentException::class.java) { selectedCertificatePin(true, "", origin, origin) }
        assertThrows(IllegalArgumentException::class.java) { selectedCertificatePin(true, pin, origin, "https://other") }
    }
    @Test fun enrollmentRejectsCleartextBeforeConnecting() {
        assertThrows(IllegalArgumentException::class.java) { probeServerCertificate("http://volmon") }
    }
}
