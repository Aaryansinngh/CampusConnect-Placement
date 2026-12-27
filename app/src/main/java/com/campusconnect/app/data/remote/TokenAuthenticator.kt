package com.campusconnect.app.data.remote

import com.campusconnect.app.data.model.RefreshTokenRequest
import com.campusconnect.app.data.model.TokenResponse
import com.campusconnect.app.utils.SafeLog
import com.campusconnect.app.utils.SessionManager
import okhttp3.Authenticator
import okhttp3.Request
import okhttp3.Response
import okhttp3.Route
import retrofit2.Call
import retrofit2.http.Body
import retrofit2.http.POST

private const val TAG = "TokenAuthenticator"

interface RefreshTokenService {
    @POST("auth/refresh")
    fun refreshToken(@Body request: RefreshTokenRequest): Call<TokenResponse>
}

fun interface TokenRefresher {
    fun refresh(refreshToken: String): TokenResponse?
}

class TokenAuthenticator(
    private val sessionManager: SessionManager,
    private val tokenRefresher: TokenRefresher
) : Authenticator {

    private val refreshLock = Any()

    override fun authenticate(route: Route?, response: Response): Request? {
        val path = response.request.url.encodedPath
        if (path.endsWith("/auth/login") ||
            path.endsWith("/auth/refresh") ||
            path.contains("/auth/register")
        ) {
            return null
        }

        // Prevent infinite retry loops: retry any request at most once after 401
        if (authFailureCount(response) >= 2) {
            SafeLog.w(TAG, "authenticate: retry limit reached for $path; clearing session")
            sessionManager.logout()
            return null
        }

        val failedToken = response.request.header("Authorization")
            ?.removePrefix("Bearer ")
            ?.trim()

        synchronized(refreshLock) {
            val currentAccessToken = sessionManager.getAccessToken()
            // Another concurrent request already refreshed the token while waiting for the lock
            if (!currentAccessToken.isNullOrBlank() && currentAccessToken != failedToken) {
                SafeLog.d(TAG, "authenticate: reusing newly refreshed token for $path")
                return response.request.newBuilder()
                    .header("Authorization", "Bearer $currentAccessToken")
                    .build()
            }

            val storedRefreshToken = sessionManager.getRefreshToken()
            if (storedRefreshToken.isNullOrBlank()) {
                SafeLog.w(TAG, "authenticate: missing refresh token; clearing session")
                sessionManager.logout()
                return null
            }

            return try {
                SafeLog.d(TAG, "authenticate: refreshing expired access token for $path")
                val refreshed = tokenRefresher.refresh(storedRefreshToken)
                if (refreshed == null ||
                    refreshed.accessToken.isBlank() ||
                    refreshed.refreshToken.isBlank()
                ) {
                    SafeLog.w(TAG, "authenticate: refresh rejected by backend; clearing session")
                    sessionManager.logout()
                    null
                } else {
                    sessionManager.saveAuthTokens(refreshed.accessToken, refreshed.refreshToken)
                    SafeLog.i(TAG, "authenticate: token refresh succeeded; retrying original request")
                    response.request.newBuilder()
                        .header("Authorization", "Bearer ${refreshed.accessToken}")
                        .build()
                }
            } catch (e: Exception) {
                SafeLog.e(TAG, "authenticate: token refresh error (${e.javaClass.simpleName}); clearing session")
                sessionManager.logout()
                null
            }
        }
    }

    private fun authFailureCount(response: Response): Int {
        var count = 0
        var curr: Response? = response
        while (curr != null) {
            if (curr.code == 401) count++
            curr = curr.priorResponse
        }
        return count
    }
}
