package com.campusconnect.app

import android.content.Context
import android.content.ContextWrapper
import android.content.SharedPreferences
import com.campusconnect.app.data.firebase.FirebaseManager
import com.campusconnect.app.data.model.PlacementDriveModel
import com.campusconnect.app.data.model.RefreshTokenRequest
import com.campusconnect.app.data.model.StudentProfile
import com.campusconnect.app.data.model.User
import com.campusconnect.app.data.remote.ApiService
import com.campusconnect.app.data.remote.AuthInterceptor
import com.campusconnect.app.data.remote.RefreshTokenService
import com.campusconnect.app.data.remote.TokenAuthenticator
import com.campusconnect.app.data.remote.TokenRefresher
import com.campusconnect.app.data.repository.AuthRepositoryImpl
import com.campusconnect.app.data.repository.PlacementDriveCache
import com.campusconnect.app.data.repository.PlacementRepositoryImpl
import com.campusconnect.app.utils.Resource
import com.campusconnect.app.utils.SessionManager
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.async
import kotlinx.coroutines.awaitAll
import kotlinx.coroutines.runBlocking
import okhttp3.OkHttpClient
import okhttp3.mockwebserver.Dispatcher
import okhttp3.mockwebserver.MockResponse
import okhttp3.mockwebserver.MockWebServer
import okhttp3.mockwebserver.RecordedRequest
import org.junit.After
import org.junit.Assert.*
import org.junit.Before
import org.junit.Test
import retrofit2.Retrofit
import retrofit2.converter.gson.GsonConverterFactory
import java.lang.reflect.Proxy
import java.util.concurrent.ConcurrentHashMap
import java.util.concurrent.atomic.AtomicInteger

class TokenLifecycleTest {

    private lateinit var server: MockWebServer
    private lateinit var sessionManager: SessionManager
    private lateinit var apiService: ApiService
    private lateinit var authRepository: AuthRepositoryImpl
    private lateinit var placementRepository: PlacementRepositoryImpl
    private lateinit var inMemoryCache: TestDriveCache

    private class TestDriveCache : PlacementDriveCache {
        val drives = mutableListOf<PlacementDriveModel>()
        override suspend fun syncDrives(drives: List<PlacementDriveModel>, universityId: String?) {
            this.drives.clear()
            this.drives.addAll(drives)
        }

        override suspend fun getCachedDrives(universityId: String?): FirebaseManager.CachedDrivesResult {
            return FirebaseManager.CachedDrivesResult(drives.toList(), System.currentTimeMillis(), isExpired = false)
        }
    }

    @Before
    fun setup() {
        server = MockWebServer()
        server.start()

        sessionManager = SessionManager(createThreadSafeInMemoryContext())

        // Separate refresh client without TokenAuthenticator (mirrors ApiClient production setup)
        val refreshService = Retrofit.Builder()
            .baseUrl(server.url("/api/"))
            .client(OkHttpClient.Builder().build())
            .addConverterFactory(GsonConverterFactory.create())
            .build()
            .create(RefreshTokenService::class.java)

        val tokenAuthenticator = TokenAuthenticator(
            sessionManager = sessionManager,
            tokenRefresher = TokenRefresher { refreshToken ->
                val resp = refreshService.refreshToken(RefreshTokenRequest(refreshToken)).execute()
                if (resp.isSuccessful) resp.body() else null
            }
        )

        val mainOkHttp = OkHttpClient.Builder()
            .addInterceptor(AuthInterceptor(sessionManager))
            .authenticator(tokenAuthenticator)
            .build()

        apiService = Retrofit.Builder()
            .baseUrl(server.url("/api/"))
            .client(mainOkHttp)
            .addConverterFactory(GsonConverterFactory.create())
            .build()
            .create(ApiService::class.java)

        inMemoryCache = TestDriveCache()
        authRepository = AuthRepositoryImpl(
            sessionManager = sessionManager,
            apiService = apiService,
            firebaseSyncLogin = { _, _ -> throw RuntimeException("Firebase unavailable") },
            firebaseLogout = {}
        )
        placementRepository = PlacementRepositoryImpl(
            sessionManager = sessionManager,
            apiService = apiService,
            driveCache = inMemoryCache
        )
    }

    @After
    fun tearDown() {
        server.shutdown()
    }

    @Test
    fun expiredAccessToken_refreshesOnceAndRetriesPlacementDrivesSuccessfully() = runBlocking {
        sessionManager.saveAuthTokens("expired.access.jwt", "valid.refresh.jwt")
        sessionManager.saveUser(User(uid = "u1", name = "Alex", email = "alex.cs@apex.edu", role = User.ROLE_STUDENT))
        sessionManager.saveStudentProfile(StudentProfile(id = "s1", universityId = "univ-ait"))

        val refreshCount = AtomicInteger(0)
        val drivesCount = AtomicInteger(0)

        server.dispatcher = object : Dispatcher() {
            override fun dispatch(request: RecordedRequest): MockResponse {
                return when (request.path) {
                    "/api/placement-drives" -> {
                        val attempt = drivesCount.incrementAndGet()
                        val auth = request.getHeader("Authorization")
                        if (auth == "Bearer fresh.access.jwt") {
                            MockResponse().setResponseCode(200).setBody(
                                """[{"id":"d1","university_id":"univ-ait","company_id":"c1","company_name":"Google","job_title":"SDE-1","job_description":"Core","salary_package_ctc":"32 LPA","job_location":"BLR","employment_type":"FULL_TIME","vacancies":5,"status":"APPROVED","application_deadline":"2026-12-20"}]"""
                            )
                        } else {
                            assertEquals(1, attempt)
                            MockResponse().setResponseCode(401).setBody("""{"detail":"Token expired"}""")
                        }
                    }
                    "/api/auth/refresh" -> {
                        refreshCount.incrementAndGet()
                        val body = request.body.readUtf8()
                        assertTrue(body.contains("valid.refresh.jwt"))
                        assertNull(request.getHeader("Authorization"))
                        MockResponse().setResponseCode(200).setBody(
                            """{"access_token":"fresh.access.jwt","refresh_token":"rotated.refresh.jwt","token_type":"bearer","expires_in":3600}"""
                        )
                    }
                    else -> MockResponse().setResponseCode(404)
                }
            }
        }

        val res = placementRepository.getPlacementDrives()

        assertTrue("Expected Resource.Success after transparent refresh", res is Resource.Success)
        assertFalse(res.isFromCache)
        assertEquals(1, res.data?.size)
        assertEquals("Google", res.data?.first()?.resolveCompanyName())
        assertEquals(1, refreshCount.get())
        assertEquals(2, drivesCount.get())
        assertEquals("fresh.access.jwt", sessionManager.getAccessToken())
        assertEquals("rotated.refresh.jwt", sessionManager.getRefreshToken())
    }

    @Test
    fun getCurrentUser_withExpiredAccessToken_refreshesAndReturnsVerifiedBackendRole() = runBlocking {
        sessionManager.saveAuthTokens("expired.access", "valid.refresh")
        sessionManager.saveUser(User(uid = "u1", name = "Old", email = "tpo@apex.edu", role = User.ROLE_STUDENT))

        server.dispatcher = object : Dispatcher() {
            override fun dispatch(request: RecordedRequest): MockResponse {
                return when (request.path) {
                    "/api/auth/me" -> {
                        if (request.getHeader("Authorization") == "Bearer fresh.tpo.access") {
                            MockResponse().setResponseCode(200).setBody(
                                """{"id":"tpo-1","email":"tpo@apex.edu","role":"TPO_ADMIN","university_id":"univ-ait","is_active":true,"is_verified":true}"""
                            )
                        } else {
                            MockResponse().setResponseCode(401)
                        }
                    }
                    "/api/auth/refresh" -> {
                        MockResponse().setResponseCode(200).setBody(
                            """{"access_token":"fresh.tpo.access","refresh_token":"fresh.tpo.refresh","token_type":"bearer","expires_in":3600}"""
                        )
                    }
                    else -> MockResponse().setResponseCode(404)
                }
            }
        }

        val verifiedUser = authRepository.getCurrentUser()

        assertNotNull(verifiedUser)
        assertEquals(User.ROLE_TPO_ADMIN, verifiedUser?.role)
        assertEquals("fresh.tpo.access", sessionManager.getAccessToken())
        assertEquals(User.ROLE_TPO_ADMIN, sessionManager.getUser()?.role)
    }

    @Test
    fun invalidRefreshToken_clearsSessionAndReturnsAuthError() = runBlocking {
        sessionManager.saveAuthTokens("expired.access", "invalid.refresh")
        sessionManager.saveUser(User(uid = "u1", name = "Alex", email = "alex.cs@apex.edu", role = User.ROLE_STUDENT))

        val refreshCount = AtomicInteger(0)
        server.dispatcher = object : Dispatcher() {
            override fun dispatch(request: RecordedRequest): MockResponse {
                return when (request.path) {
                    "/api/placement-drives" -> MockResponse().setResponseCode(401)
                    "/api/auth/refresh" -> {
                        refreshCount.incrementAndGet()
                        MockResponse().setResponseCode(401).setBody("""{"detail":"Invalid or expired refresh token."}""")
                    }
                    else -> MockResponse().setResponseCode(404)
                }
            }
        }

        val res = placementRepository.getPlacementDrives()

        assertTrue(res is Resource.Error)
        assertEquals(1, refreshCount.get())
        assertNull(sessionManager.getAccessToken())
        assertNull(sessionManager.getRefreshToken())
        assertNull(sessionManager.getUser())
        assertFalse(sessionManager.isLoggedIn())
        assertNull(authRepository.getCurrentUser())
    }

    @Test
    fun concurrent401Responses_triggerSingleRefreshAndRetryAllCallers() = runBlocking {
        sessionManager.saveAuthTokens("expired.concurrent.jwt", "valid.concurrent.refresh")
        sessionManager.saveUser(User(uid = "u1", name = "Alex", email = "alex.cs@apex.edu", role = User.ROLE_STUDENT))

        val refreshCalls = AtomicInteger(0)
        server.dispatcher = object : Dispatcher() {
            override fun dispatch(request: RecordedRequest): MockResponse {
                return when (request.path) {
                    "/api/placement-drives" -> {
                        if (request.getHeader("Authorization") == "Bearer shared.fresh.jwt") {
                            MockResponse().setResponseCode(200).setBody("[]")
                        } else {
                            MockResponse().setResponseCode(401)
                        }
                    }
                    "/api/auth/refresh" -> {
                        refreshCalls.incrementAndGet()
                        Thread.sleep(60)
                        MockResponse().setResponseCode(200).setBody(
                            """{"access_token":"shared.fresh.jwt","refresh_token":"shared.fresh.refresh","token_type":"bearer","expires_in":3600}"""
                        )
                    }
                    else -> MockResponse().setResponseCode(404)
                }
            }
        }

        val results = (1..4).map {
            async(Dispatchers.IO) { placementRepository.getPlacementDrives() }
        }.awaitAll()

        assertTrue(results.all { it is Resource.Success })
        assertEquals("Concurrent 401s must trigger exactly 1 refresh call", 1, refreshCalls.get())
        assertEquals("shared.fresh.jwt", sessionManager.getAccessToken())
        assertEquals("shared.fresh.refresh", sessionManager.getRefreshToken())
    }

    @Test
    fun retryLimit_stopsAfterSingleRetryWhenBackendStillReturns401_andClearsSession() = runBlocking {
        sessionManager.saveAuthTokens("old.jwt", "refresh.jwt")
        sessionManager.saveUser(User(uid = "u1", name = "Alex", email = "alex.cs@apex.edu", role = User.ROLE_STUDENT))

        val drivesAttempts = AtomicInteger(0)
        val refreshAttempts = AtomicInteger(0)

        server.dispatcher = object : Dispatcher() {
            override fun dispatch(request: RecordedRequest): MockResponse {
                return when (request.path) {
                    "/api/placement-drives" -> {
                        drivesAttempts.incrementAndGet()
                        // Still 401 even after refresh!
                        MockResponse().setResponseCode(401)
                    }
                    "/api/auth/refresh" -> {
                        refreshAttempts.incrementAndGet()
                        MockResponse().setResponseCode(200).setBody(
                            """{"access_token":"rejected.new.jwt","refresh_token":"rejected.new.refresh","token_type":"bearer","expires_in":3600}"""
                        )
                    }
                    else -> MockResponse().setResponseCode(404)
                }
            }
        }

        val res = placementRepository.getPlacementDrives()

        assertTrue(res is Resource.Error)
        assertEquals("Must attempt original request + at most 1 retry", 2, drivesAttempts.get())
        assertEquals("Must refresh only once before hitting retry limit", 1, refreshAttempts.get())
        assertNull(sessionManager.getAccessToken())
        assertNull(sessionManager.getRefreshToken())
        assertNull(sessionManager.getUser())
    }

    @Test
    fun missingTokens_andLogout_clearSessionCompletely() = runBlocking {
        // Missing refresh token even when access token is present -> no authenticated session
        sessionManager.saveUser(User(uid = "u1", name = "Alex", email = "alex.cs@apex.edu", role = User.ROLE_STUDENT))
        sessionManager.saveAuthTokens("only.access.token", "")
        assertNull(authRepository.getCurrentUser())
        assertNull(sessionManager.getAccessToken())

        // Login persists both tokens even when Firebase throws, and logout clears both tokens
        server.enqueue(
            MockResponse().setResponseCode(200).setBody(
                """{"access_token":"login.access","refresh_token":"login.refresh","token_type":"bearer","expires_in":3600}"""
            )
        )
        server.enqueue(
            MockResponse().setResponseCode(200).setBody(
                """{"id":"u1","email":"alex.cs@apex.edu","role":"STUDENT","university_id":"univ-ait","is_active":true,"is_verified":true}"""
            )
        )
        server.enqueue(MockResponse().setResponseCode(200).setBody("""{"message":"Logged out successfully."}"""))

        val loginRes = authRepository.login("alex.cs@apex.edu", "Student123!")
        assertTrue("Firebase failure must not invalidate FastAPI login", loginRes is Resource.Success)
        assertEquals("login.access", sessionManager.getAccessToken())
        assertEquals("login.refresh", sessionManager.getRefreshToken())

        authRepository.logout()
        assertNull(sessionManager.getAccessToken())
        assertNull(sessionManager.getRefreshToken())
        assertNull(sessionManager.getUser())
        assertFalse(sessionManager.isLoggedIn())
    }

    private fun createThreadSafeInMemoryContext(): Context {
        val store = ConcurrentHashMap<String, Any?>()
        val editor = Proxy.newProxyInstance(
            SharedPreferences.Editor::class.java.classLoader,
            arrayOf(SharedPreferences.Editor::class.java)
        ) { proxy, method, args ->
            when (method.name) {
                "putString" -> {
                    val key = args[0] as String
                    val value = args[1]
                    if (value == null) store.remove(key) else store[key] = value
                    proxy
                }
                "putBoolean" -> {
                    store[args[0] as String] = args[1]
                    proxy
                }
                "remove" -> {
                    store.remove(args[0] as String)
                    proxy
                }
                "clear" -> {
                    store.clear()
                    proxy
                }
                "apply" -> Unit
                "commit" -> true
                else -> proxy
            }
        } as SharedPreferences.Editor

        val prefs = Proxy.newProxyInstance(
            SharedPreferences::class.java.classLoader,
            arrayOf(SharedPreferences::class.java)
        ) { _, method, args ->
            when (method.name) {
                "getString" -> store[args[0] as String] as? String ?: args[1]
                "getBoolean" -> store[args[0] as String] as? Boolean ?: args[1]
                "edit" -> editor
                else -> null
            }
        } as SharedPreferences

        return object : ContextWrapper(null) {
            override fun getSharedPreferences(name: String?, mode: Int): SharedPreferences = prefs
            override fun getApplicationContext(): Context = this
        }
    }
}
