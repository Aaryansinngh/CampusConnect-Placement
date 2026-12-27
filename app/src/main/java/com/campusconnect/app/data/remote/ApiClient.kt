package com.campusconnect.app.data.remote

import android.content.Context
import com.campusconnect.app.BuildConfig
import com.campusconnect.app.data.model.RefreshTokenRequest
import com.campusconnect.app.utils.SessionManager
import okhttp3.OkHttpClient
import okhttp3.logging.HttpLoggingInterceptor
import retrofit2.Retrofit
import retrofit2.converter.gson.GsonConverterFactory
import java.util.concurrent.TimeUnit

object ApiClient {
    private var retrofit: Retrofit? = null
    private var apiService: ApiService? = null

    fun getService(context: Context): ApiService {
        if (apiService != null) return apiService!!

        val sessionManager = SessionManager(context.applicationContext)
        val authInterceptor = AuthInterceptor(sessionManager)

        // Log headers only in debug builds and redact Authorization/Cookie; disable HTTP logging in release
        val loggingInterceptor = HttpLoggingInterceptor().apply {
            level = if (BuildConfig.DEBUG) HttpLoggingInterceptor.Level.HEADERS else HttpLoggingInterceptor.Level.NONE
            redactHeader("Authorization")
            redactHeader("Cookie")
        }

        // Dedicated lightweight OkHttpClient for /auth/refresh (prevents authenticator recursion/deadlock)
        val refreshHttpClient = OkHttpClient.Builder()
            .addInterceptor(loggingInterceptor)
            .connectTimeout(15, TimeUnit.SECONDS)
            .readTimeout(15, TimeUnit.SECONDS)
            .writeTimeout(15, TimeUnit.SECONDS)
            .build()

        val refreshService = Retrofit.Builder()
            .baseUrl(ApiConstants.BASE_URL)
            .client(refreshHttpClient)
            .addConverterFactory(GsonConverterFactory.create())
            .build()
            .create(RefreshTokenService::class.java)

        val tokenAuthenticator = TokenAuthenticator(
            sessionManager = sessionManager,
            tokenRefresher = TokenRefresher { refreshToken ->
                val response = refreshService.refreshToken(RefreshTokenRequest(refreshToken)).execute()
                if (response.isSuccessful) response.body() else null
            }
        )

        val okHttpClient = OkHttpClient.Builder()
            .addInterceptor(authInterceptor)
            .authenticator(tokenAuthenticator)
            .addInterceptor(loggingInterceptor)
            .connectTimeout(15, TimeUnit.SECONDS)
            .readTimeout(15, TimeUnit.SECONDS)
            .writeTimeout(15, TimeUnit.SECONDS)
            .build()

        retrofit = Retrofit.Builder()
            .baseUrl(ApiConstants.BASE_URL)
            .client(okHttpClient)
            .addConverterFactory(GsonConverterFactory.create())
            .build()

        apiService = retrofit!!.create(ApiService::class.java)
        return apiService!!
    }
}
