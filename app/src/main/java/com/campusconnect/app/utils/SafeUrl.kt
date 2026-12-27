package com.campusconnect.app.utils

import java.net.URI

/**
 * Validates and normalizes external URLs so only http/https URLs with a host are accepted or displayed.
 */
object SafeUrl {
    fun safeHttpUrl(raw: String?): String? {
        if (raw.isNullOrBlank()) return null
        val trimmed = raw.trim()
        return try {
            val uri = URI(trimmed)
            val scheme = uri.scheme?.lowercase()
            if ((scheme == "http" || scheme == "https") && !uri.host.isNullOrBlank()) {
                trimmed
            } else {
                null
            }
        } catch (_: Exception) {
            null
        }
    }
}
