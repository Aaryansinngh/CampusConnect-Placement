package com.campusconnect.app.data.repository

/**
 * Release builds intentionally contain no demo credentials.
 */
internal object DemoCredentials {
    val ACCOUNTS: Map<String, Pair<String, String>> = emptyMap()
}
