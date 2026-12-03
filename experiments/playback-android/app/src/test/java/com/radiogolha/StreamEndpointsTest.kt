package com.radiogolha

import org.junit.Assert.*
import org.junit.Test

class StreamEndpointsTest {
    @Test fun onlyExactGolhaAliasMapsToLegacyTransports() {
        assertEquals(listOf("mmsh://www.radiogolha.net:8080/RadioGolha", "mmst://www.radiogolha.net/RadioGolha"),
            StreamEndpoints.attempts("mms://www.radiogolha.net/RadioGolha"))
        assertThrows(IllegalArgumentException::class.java) { StreamEndpoints.attempts("mms://other.example/live") }
        assertEquals(listOf("mmsh://other.example/live"), StreamEndpoints.attempts("mmsh://other.example/live"))
    }

    @Test fun preservesExplicitPathQueryAndPortButRejectsUnsupportedInputs() {
        assertEquals(listOf("https://example.com:8443/live%20radio?token=abc"),
            StreamEndpoints.attempts("HTTPS://example.com:8443/live%20radio?token=abc"))
        for (invalid in listOf("file:///local", "https://user@example.com/live", "https://example.com/#x",
            "https://example.com/\n", "https://", "https://example.com:0/", "https://example.com:65536/")) {
            assertThrows(IllegalArgumentException::class.java) { StreamEndpoints.attempts(invalid) }
        }
    }

    @Test fun normalRedirectsAllowRelativeAndUpgradeButNeverDowngrade() {
        assertEquals("https://example.com/new", StreamEndpoints.redirect("https://example.com/live", "/new"))
        assertEquals("https://other.example/live", StreamEndpoints.redirect("http://example.com/live", "https://other.example/live"))
        assertThrows(IllegalArgumentException::class.java) { StreamEndpoints.redirect("https://example.com/live", "http://example.com/new") }
        assertThrows(IllegalArgumentException::class.java) { StreamEndpoints.redirect("http://example.com/live", "file:///local") }
    }

    @Test fun acceptsOnlyTheQualifiedRadioJarEdgeAndStationPath() {
        assertEquals("http://nab.radiojar.com/iintl_c?token=abc", StreamEndpoints.iranRedirect("http://nab.radiojar.com/iintl_c?token=abc"))
        for (invalid in listOf("http://nab.radiojar.com.evil.example/iintl_c", "http://nab.radiojar.com:8080/iintl_c",
            "http://nab.radiojar.com/other", "file:///iintl_c", "/iintl_c")) {
            assertThrows(IllegalArgumentException::class.java) { StreamEndpoints.iranRedirect(invalid) }
        }
    }
}
