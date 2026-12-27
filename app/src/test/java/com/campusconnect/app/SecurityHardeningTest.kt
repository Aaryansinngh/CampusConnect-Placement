package com.campusconnect.app

import com.campusconnect.app.data.remote.ApiConstants
import com.campusconnect.app.utils.SafeUrl
import org.junit.Assert.*
import org.junit.Test

class SecurityHardeningTest {

    @Test
    fun safeUrl_allowsHttpAndHttps_andRejectsDangerousSchemes() {
        assertEquals(
            "https://res.cloudinary.com/demo/resume.pdf",
            SafeUrl.safeHttpUrl("  https://res.cloudinary.com/demo/resume.pdf  ")
        )
        assertEquals("http://example.com/logo.png", SafeUrl.safeHttpUrl("http://example.com/logo.png"))

        assertNull(SafeUrl.safeHttpUrl("javascript:alert(1)"))
        assertNull(SafeUrl.safeHttpUrl("JAVASCRIPT:alert(1)"))
        assertNull(SafeUrl.safeHttpUrl("data:text/html,<script>alert(1)</script>"))
        assertNull(SafeUrl.safeHttpUrl("file:///etc/passwd"))
        assertNull(SafeUrl.safeHttpUrl("content://com.example/secret"))
        assertNull(SafeUrl.safeHttpUrl("   "))
        assertNull(SafeUrl.safeHttpUrl(null))
    }

    @Test
    fun debugBuildConfig_pointsToEmulatorBackend_andEnablesDebug() {
        assertTrue(BuildConfig.DEBUG)
        assertEquals("http://10.0.2.2:8000/api/", ApiConstants.BASE_URL)
    }
}
