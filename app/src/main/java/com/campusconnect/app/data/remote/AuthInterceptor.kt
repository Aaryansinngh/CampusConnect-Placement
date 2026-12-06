package com.campusconnect.app.data.remote

import com.campusconnect.app.utils.SessionManager
import okhttp3.Interceptor
import okhttp3.Response

class AuthInterceptor(private val sessionManager: SessionManager) : Interceptor {
    override fun intercept(chain: Interceptor.Chain): Response {
        val originalRequest = chain.request()
        val path = originalRequest.url.encodedPath

        val isPublicAuthCall = path.endsWith("/auth/login") ||
            path.endsWith("/auth/refresh") ||
            path.contains("/auth/register")

        // Do not overwrite an explicit Authorization header (e.g. from TokenAuthenticator retry)
        val hasExplicitAuth = !originalRequest.header("Authorization").isNullOrBlank()
        val token = if (!isPublicAuthCall && !hasExplicitAuth) sessionManager.getAccessToken() else null

        val newRequest = if (!token.isNullOrBlank()) {
            originalRequest.newBuilder()
                .header("Authorization", "Bearer $token")
                .header("Accept", "application/json")
                .build()
        } else {
            originalRequest.newBuilder()
                .header("Accept", "application/json")
                .build()
        }

        return chain.proceed(newRequest)
    }
}
