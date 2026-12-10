package io.axpert.platform

import org.junit.Assert.*
import org.junit.Test

class ServerOriginTest {
    @Test fun normalizesDefaultPortsAndHostCase() {
        assertEquals("https://volmon.local", serverOrigin("https://VOLMON.local:443/admin"))
        assertEquals("https://volmon.local:8443", serverOrigin("https://volmon.local:8443/"))
    }
    @Test fun rejectsCredentialsAndNonWebSchemes() {
        assertNull(serverOrigin("https://user:password@evil.test/"))
        assertNull(serverOrigin("javascript:alert(1)"))
        assertNull(serverOrigin("file:///etc/passwd"))
        assertNull(serverOrigin("https://"))
        assertNull(serverOrigin("https://volmon:99999/"))
    }
    @Test fun distinguishesOriginLookalikesAndScheme() {
        val expected = serverOrigin("https://volmon.local:8443")
        assertNotEquals(expected, serverOrigin("https://volmon.local.evil.test:8443"))
        assertNotEquals(expected, serverOrigin("http://volmon.local:8443"))
        assertNotEquals(expected, serverOrigin("https://volmon.local:8444"))
    }
}
