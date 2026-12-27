package com.campusconnect.app.data.repository

import com.campusconnect.app.data.model.User

/**
 * Debug-only demo accounts matching backend/scripts/seed_data.py.
 * Release builds compile src/release/DemoCredentials.kt (empty map) so no passwords ship in production APKs.
 */
internal object DemoCredentials {
    val ACCOUNTS: Map<String, Pair<String, String>> = mapOf(
        User.ROLE_STUDENT to ("alex.cs@apex.edu" to "Student123!"),
        User.ROLE_TPO_ADMIN to ("tpo@apex.edu" to "TpoPassword123!"),
        User.ROLE_SUPER_ADMIN to ("superadmin@campusconnect.edu" to "AdminSecure2026!"),
        User.ROLE_RECRUITER to ("google.recruiter@google.com" to "Recruiter123!")
    )
}
