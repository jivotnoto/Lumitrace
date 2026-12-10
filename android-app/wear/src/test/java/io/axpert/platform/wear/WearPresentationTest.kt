package io.axpert.platform.wear

import org.json.JSONObject
import org.junit.Assert.*
import org.junit.Test

class WearPresentationTest {
    @Test fun originRejectsUnsafeEndpoints() {
        assertEquals("https://volmon:8443", wearOrigin("volmon:8443/"))
        for (url in listOf("http://volmon", "https://user:pass@volmon", "https://volmon/admin", "https://volmon?x=1")) {
            assertThrows(Exception::class.java) { wearOrigin(url) }
        }
    }
    @Test fun forecastDoesNotPretendToBeChargingState() {
        val data = JSONObject("""{"config":{"enabled":true,"weather_aware_enabled":true,"weather_provider":"open-meteo"},"runtime":{"last_weather_check":{"provider":"open-meteo","available":true,"should_charge":false}}}""")
        assertEquals("Forecast suggests skipping charge", weatherDecision(data))
        data.getJSONObject("runtime").getJSONObject("last_weather_check").put("available", false).put("proceed", true)
        assertEquals("Forecast unavailable: charge by policy", weatherDecision(data))
        data.getJSONObject("config").put("enabled", false)
        assertEquals("Night schedule disabled", weatherDecision(data))
    }
    @Test fun partialFailureShowsCommand() {
        val result = JSONObject("""{"status":"partial_failure","commands":[{"command":"MUCHGC0010","status":"failure","error":"NAK"}]}""")
        assertTrue(chargingResult(result).contains("MUCHGC0010: NAK"))
    }
}
