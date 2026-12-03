package com.radiogolha

import java.io.IOException
import java.net.HttpURLConnection
import java.net.Proxy
import java.net.URI
import java.util.Locale

internal object StreamEndpoints {
    private const val GOLHA = "mms://www.radiogolha.net/RadioGolha"
    private const val IRAN = "https://stream.radiojar.com/iintl_c"
    private const val INVALID = "Use HTTP, HTTPS, MMSH, MMST, or the original Radio Golha MMS address."
    private val edge = Regex("n[0-9a-f]{2}\\.radiojar\\.com")

    fun attempts(source: String): List<String> {
        if (source == GOLHA) return listOf("mmsh://www.radiogolha.net:8080/RadioGolha", "mmst://www.radiogolha.net/RadioGolha")
        val uri = checked(source)
        return listOf(uri.scheme.lowercase(Locale.ROOT) + source.substring(source.indexOf(':')))
    }

    private fun checked(source: String): URI {
        require(source.length <= 4096 && source.none { it.isISOControl() || it == '\\' }) { INVALID }
        val uri = try { URI(source) } catch (_: java.net.URISyntaxException) { throw IllegalArgumentException(INVALID) }
        require(uri.scheme?.lowercase(Locale.ROOT) in setOf("http", "https", "mmsh", "mmst") &&
            !uri.host.isNullOrEmpty() && uri.rawUserInfo == null && uri.rawFragment == null &&
            (uri.port == -1 || uri.port in 1..65535)) { INVALID }
        return uri
    }

    fun iranRedirect(location: String): String {
        val uri = checked(location)
        val scheme = uri.scheme.lowercase(Locale.ROOT)
        require(scheme in setOf("http", "https") && edge.matches(uri.host.lowercase(Locale.ROOT)) &&
            uri.rawPath == "/iintl_c" && (uri.port == -1 || uri.port == if (scheme == "https") 443 else 80))
        return scheme + location.substring(location.indexOf(':'))
    }

    fun redirect(source: String, location: String): String {
        if (source == IRAN) return iranRedirect(location)
        val origin = URI(source)
        val target = checked(origin.resolve(location).toString())
        val scheme = target.scheme.lowercase(Locale.ROOT)
        require(scheme == "https" || (scheme == "http" && origin.scheme == "http")) { "Unsafe station redirect" }
        return scheme + target.toString().substring(target.scheme.length)
    }

    // FFmpeg cannot follow redirects itself. Android validates each TLS hop with default trust and hostname checks.
    fun resolve(source: String, cancelled: () -> Boolean): String {
        if (!source.startsWith("http://") && !source.startsWith("https://")) return source
        var url = source
        repeat(4) { hop ->
            if (cancelled()) throw IOException("Cancelled")
            val conn = URI(url).toURL().openConnection(Proxy.NO_PROXY) as HttpURLConnection
            try {
                conn.instanceFollowRedirects = false
                conn.connectTimeout = 3000
                conn.readTimeout = 3000
                conn.useCaches = false
                conn.setRequestProperty("User-Agent", "Lavf/62")
                conn.setRequestProperty("Icy-MetaData", "1")
                conn.setRequestProperty("Connection", "close")
                when (conn.responseCode) {
                    // Some SHOUTcast servers use an ICY status line. Native still verifies TLS and forbids redirects.
                    -1, in 200..299 -> return url
                    301, 302, 303, 307, 308 -> {
                        if (hop == 3) throw IOException("Too many station redirects")
                        url = redirect(url, conn.getHeaderField("Location") ?: throw IOException("Missing station redirect"))
                        if (source == IRAN) return url // one qualified edge hop; native does not follow another redirect
                    }
                    else -> throw IOException("Station did not respond successfully")
                }
            } finally {
                conn.disconnect()
            }
        }
        throw IOException("No station response")
    }
}
