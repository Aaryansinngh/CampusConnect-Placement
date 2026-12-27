package com.campusconnect.app.data.remote

import com.campusconnect.app.BuildConfig

object ApiConstants {
    // Debug: http://10.0.2.2:8000/api/ ; Release: HTTPS production URL from BuildConfig
    val BASE_URL: String
        get() = BuildConfig.API_BASE_URL
}
