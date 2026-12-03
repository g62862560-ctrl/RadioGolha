package com.radiogolha

import android.content.Context
import android.util.Base64
import java.io.File
import java.io.IOException
import java.security.KeyStore

internal object NativeTrust {
    // Use Android's current system trust set, not a stale bundled CA list or user-installed roots.
    fun write(context: Context): File {
        val store = KeyStore.getInstance("AndroidCAStore").apply { load(null) }
        val output = File.createTempFile("native-ca-", ".pem", context.cacheDir)
        try {
            var count = 0
            output.bufferedWriter(Charsets.US_ASCII).use { writer ->
                for (alias in store.aliases()) {
                    if (!alias.startsWith("system:")) continue
                    val cert = store.getCertificate(alias) ?: continue
                    writer.write("-----BEGIN CERTIFICATE-----\n")
                    writer.write(Base64.encodeToString(cert.encoded, Base64.NO_WRAP).chunked(64).joinToString("\n"))
                    writer.write("\n-----END CERTIFICATE-----\n")
                    ++count
                }
            }
            if (count == 0) throw IOException("No Android system CAs available")
            return output
        } catch (e: Exception) {
            output.delete()
            throw e
        }
    }
}
