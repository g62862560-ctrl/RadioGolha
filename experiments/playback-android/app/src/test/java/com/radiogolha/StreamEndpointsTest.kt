package com.radiogolha

import java.io.IOException
import java.net.InetAddress
import java.net.ServerSocket
import org.junit.Assert.*
import org.junit.Test

class StreamEndpointsTest {
    @Test fun httpPreflightFollowsLocalRedirectAndDistinguishesPermanentFromTransientFailure() {
        val server = ServerSocket(0, 8, InetAddress.getByName("127.0.0.1"))
        val worker = Thread {
            while (!server.isClosed) {
                val client = try { server.accept() } catch (_: IOException) { break }
                client.use { socket ->
                    val line = socket.getInputStream().bufferedReader().readLine() ?: return@use
                    val path = line.split(' ').getOrNull(1) ?: "/"
                    val response = when (path) {
                        "/start" -> "HTTP/1.1 302 Found\r\nLocation: /live\r\nContent-Length: 0\r\nConnection: close\r\n\r\n"
                        "/live" -> "HTTP/1.1 200 OK\r\nContent-Length: 0\r\nConnection: close\r\n\r\n"
                        "/missing" -> "HTTP/1.1 404 Not Found\r\nContent-Length: 0\r\nConnection: close\r\n\r\n"
                        "/try-later" -> "HTTP/1.1 503 Service Unavailable\r\nContent-Length: 0\r\nConnection: close\r\n\r\n"
                        "/rate-limit" -> "HTTP/1.1 429 Too Many Requests\r\nContent-Length: 0\r\nConnection: close\r\n\r\n"
                        else -> "HTTP/1.1 500 Error\r\nContent-Length: 0\r\nConnection: close\r\n\r\n"
                    }
                    socket.getOutputStream().write(response.toByteArray())
                }
            }
        }.apply { isDaemon = true; start() }
        try {
            val base = "http://127.0.0.1:${server.localPort}"
            assertEquals("$base/live", StreamEndpoints.Preflight().resolve("$base/start"))
            assertThrows(StreamEndpoints.PermanentFailure::class.java) { StreamEndpoints.Preflight().resolve("$base/missing") }
            for (path in listOf("/try-later", "/rate-limit")) {
                val error = assertThrows(IOException::class.java) { StreamEndpoints.Preflight().resolve(base + path) }
                assertFalse(error is StreamEndpoints.PermanentFailure)
            }
        } finally {
            server.close()
            worker.join(1000)
        }
    }

    @Test fun cancelledPreflightDoesNotOpenAnyTransport() {
        val preflight = StreamEndpoints.Preflight()
        preflight.cancel()
        assertThrows(InterruptedException::class.java) { preflight.resolve("mmst://fixture.test/live") }
    }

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
