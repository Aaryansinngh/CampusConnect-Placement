package com.campusconnect.app

import android.content.Context
import android.content.ContextWrapper
import android.content.SharedPreferences
import androidx.arch.core.executor.testing.InstantTaskExecutorRule
import com.campusconnect.app.data.firebase.FirebaseManager
import com.campusconnect.app.data.model.EligibilityCriteriaModel
import com.campusconnect.app.data.model.PlacementDriveModel
import com.campusconnect.app.data.model.StudentProfile
import com.campusconnect.app.data.remote.ApiService
import com.campusconnect.app.data.remote.AuthInterceptor
import com.campusconnect.app.data.repository.PlacementDriveCache
import com.campusconnect.app.data.repository.PlacementRepositoryImpl
import com.campusconnect.app.utils.Resource
import com.campusconnect.app.utils.SessionManager
import com.campusconnect.app.viewmodel.PlacementViewModel
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.ExperimentalCoroutinesApi
import kotlinx.coroutines.runBlocking
import kotlinx.coroutines.test.TestCoroutineScheduler
import kotlinx.coroutines.test.TestDispatcher
import kotlinx.coroutines.test.UnconfinedTestDispatcher
import kotlinx.coroutines.test.resetMain
import kotlinx.coroutines.test.setMain
import okhttp3.OkHttpClient
import okhttp3.mockwebserver.MockResponse
import okhttp3.mockwebserver.MockWebServer
import org.junit.After
import org.junit.Assert.*
import org.junit.Before
import org.junit.Rule
import org.junit.Test
import retrofit2.Retrofit
import retrofit2.converter.gson.GsonConverterFactory
import java.lang.reflect.Proxy

@OptIn(ExperimentalCoroutinesApi::class)
class PlacementSyncTest {

    @get:Rule
    val instantExecutorRule = InstantTaskExecutorRule()

    private lateinit var testDispatcher: TestDispatcher
    private lateinit var server: MockWebServer
    private lateinit var sessionManager: SessionManager
    private lateinit var apiService: ApiService
    private lateinit var inMemoryCache: InMemoryDriveCache
    private lateinit var repository: PlacementRepositoryImpl

    private class InMemoryDriveCache : PlacementDriveCache {
        var cachedDrives: MutableList<PlacementDriveModel> = mutableListOf()
        var cachedAtMs: Long? = null
        var isExpiredFlag: Boolean = false
        var syncCount: Int = 0

        override suspend fun syncDrives(drives: List<PlacementDriveModel>, universityId: String?) {
            syncCount++
            cachedDrives = drives.toMutableList()
            cachedAtMs = System.currentTimeMillis()
            isExpiredFlag = false
        }

        override suspend fun getCachedDrives(universityId: String?): FirebaseManager.CachedDrivesResult {
            return if (isExpiredFlag) {
                FirebaseManager.CachedDrivesResult(emptyList(), cachedAtMs, isExpired = true)
            } else {
                FirebaseManager.CachedDrivesResult(cachedDrives.toList(), cachedAtMs, isExpired = false)
            }
        }
    }

    @Before
    fun setup() {
        testDispatcher = UnconfinedTestDispatcher(TestCoroutineScheduler())
        Dispatchers.setMain(testDispatcher)
        server = MockWebServer()
        server.start()

        sessionManager = SessionManager(createInMemoryContext())
        sessionManager.saveAuthTokens("live.jwt.token", "live.refresh.token")
        sessionManager.saveStudentProfile(
            StudentProfile(
                id = "stu-1",
                userId = "usr-1",
                universityId = "univ-ait",
                fullName = "Alex Johnson",
                registrationNumber = "2026-CS-001"
            )
        )

        val okHttp = OkHttpClient.Builder()
            .addInterceptor(AuthInterceptor(sessionManager))
            .build()

        apiService = Retrofit.Builder()
            .baseUrl(server.url("/api/"))
            .client(okHttp)
            .addConverterFactory(GsonConverterFactory.create())
            .build()
            .create(ApiService::class.java)

        inMemoryCache = InMemoryDriveCache()
        repository = PlacementRepositoryImpl(
            sessionManager = sessionManager,
            apiService = apiService,
            driveCache = inMemoryCache,
            ioDispatcher = testDispatcher
        )
    }

    @After
    fun tearDown() {
        server.shutdown()
        Dispatchers.resetMain()
    }

    @Test
    fun getPlacementDrives_liveApi_attachesBearerToken_parsesCompany_andSyncsCache() = runBlocking {
        server.enqueue(
            MockResponse().setResponseCode(200).setBody(
                """
                [
                  {
                    "id": "drive-new-1",
                    "university_id": "univ-ait",
                    "company_id": "comp-1",
                    "company_name": "Stripe",
                    "company_logo_url": "https://cdn.example.com/stripe.png",
                    "job_title": "Platform Engineer",
                    "job_description": "Payments infrastructure",
                    "salary_package_ctc": "38.0 LPA",
                    "job_location": "Bangalore",
                    "employment_type": "FULL_TIME",
                    "vacancies": 4,
                    "status": "APPROVED",
                    "application_deadline": "2026-12-20T00:00:00Z",
                    "eligibility_criteria": {
                      "id": "crit-1",
                      "drive_id": "drive-new-1",
                      "min_cgpa": 8.0,
                      "max_backlogs": 0,
                      "required_skills": ["Kotlin", "Distributed Systems"]
                    }
                  },
                  {
                    "id": "drive-new-2",
                    "university_id": "univ-ait",
                    "company_id": "comp-2",
                    "company_name": null,
                    "company_logo_url": null,
                    "job_title": "Data Analyst",
                    "job_description": "Analytics",
                    "salary_package_ctc": "16.0 LPA",
                    "job_location": "Remote",
                    "employment_type": "FULL_TIME",
                    "vacancies": 3,
                    "status": "ACTIVE",
                    "application_deadline": "2026-12-25T00:00:00Z"
                  }
                ]
                """.trimIndent()
            )
        )

        val res = repository.getPlacementDrives()

        assertTrue(res is Resource.Success)
        assertFalse("Live API response must not be marked cached", res.isFromCache)
        val drives = res.data!!
        assertEquals(2, drives.size)
        assertEquals("Stripe", drives[0].resolveCompanyName())
        assertEquals("https://cdn.example.com/stripe.png", drives[0].companyLogoUrl)
        assertEquals("Technology Partner", drives[1].resolveCompanyName())
        assertNull(drives[1].companyLogoUrl)

        assertEquals(1, inMemoryCache.syncCount)
        assertEquals(2, inMemoryCache.cachedDrives.size)

        val req = server.takeRequest()
        assertEquals("/api/placement-drives", req.path)
        assertEquals("Bearer live.jwt.token", req.getHeader("Authorization"))
    }

    @Test
    fun getPlacementDrives_emptyApiResponse_returnsEmptyAndPurgesStaleCache() = runBlocking {
        inMemoryCache.cachedDrives.add(
            PlacementDriveModel(id = "stale-drive", companyName = "Old Corp", jobTitle = "Old Role")
        )
        server.enqueue(MockResponse().setResponseCode(200).setBody("[]"))

        val res = repository.getPlacementDrives()

        assertTrue(res is Resource.Success)
        assertFalse(res.isFromCache)
        assertTrue("Empty API result must stay empty", res.data!!.isEmpty())
        assertTrue("Empty live response must purge stale cache", inMemoryCache.cachedDrives.isEmpty())
    }

    @Test
    fun getPlacementDrives_missingToken_401_403_404_returnErrorsWithoutCacheFallback() = runBlocking {
        inMemoryCache.cachedDrives.add(
            PlacementDriveModel(id = "cached-1", companyName = "Cached Co", jobTitle = "Cached Role")
        )

        // 401 Unauthorized
        server.enqueue(MockResponse().setResponseCode(401).setBody("""{"detail":"Token expired"}"""))
        val res401 = repository.getPlacementDrives()
        assertTrue(res401 is Resource.Error)
        assertTrue(res401.message!!.contains("expired", ignoreCase = true))

        // 403 Forbidden
        server.enqueue(MockResponse().setResponseCode(403))
        val res403 = repository.getPlacementDrives()
        assertTrue(res403 is Resource.Error)
        assertTrue(res403.message!!.contains("Access denied", ignoreCase = true))

        // 404 Not Found
        server.enqueue(MockResponse().setResponseCode(404))
        val res404 = repository.getPlacementDrives()
        assertTrue(res404 is Resource.Error)
        assertTrue(res404.message!!.contains("404"))

        // Missing local JWT
        sessionManager.logout()
        val resNoToken = repository.getPlacementDrives()
        assertTrue(resNoToken is Resource.Error)
        assertEquals(3, server.requestCount)
    }

    @Test
    fun getPlacementDrives_malformedJson_returnsErrorInsteadOfCacheOrEmptySuccess() = runBlocking {
        inMemoryCache.cachedDrives.add(
            PlacementDriveModel(id = "cached-1", companyName = "Cached Co", jobTitle = "Cached Role")
        )
        // Wrong JSON root structure -> JsonSyntaxException
        server.enqueue(MockResponse().setResponseCode(200).setBody("""{"unexpected":"object"}"""))
        val resObj = repository.getPlacementDrives()
        assertTrue(resObj is Resource.Error)
        assertTrue(resObj.message!!.contains("malformed", ignoreCase = true) || resObj.message!!.contains("invalid", ignoreCase = true))

        // Syntax-broken JSON array -> MalformedJsonException
        server.enqueue(MockResponse().setResponseCode(200).setBody("""[{"id":}]"""))
        val resMalformed = repository.getPlacementDrives()
        assertTrue(resMalformed is Resource.Error)
        assertTrue(resMalformed.message!!.contains("malformed", ignoreCase = true) || resMalformed.message!!.contains("invalid", ignoreCase = true))
    }

    @Test
    fun getPlacementDrives_networkFailure_distinguishesFreshCache_expiredCache_andEmptyCache() = runBlocking {
        server.shutdown()

        // 1. Fresh non-expired cache -> Resource.Success with isFromCache=true
        inMemoryCache.cachedDrives.add(
            PlacementDriveModel(id = "cached-1", companyName = "Cached Co", jobTitle = "Backend Dev")
        )
        inMemoryCache.cachedAtMs = System.currentTimeMillis()
        inMemoryCache.isExpiredFlag = false

        val offlineCached = repository.getPlacementDrives()
        assertTrue(offlineCached is Resource.Success)
        assertTrue("Offline fallback must set isFromCache=true", offlineCached.isFromCache)
        assertEquals(1, offlineCached.data!!.size)

        // 2. Expired cache -> Resource.Error
        inMemoryCache.isExpiredFlag = true
        val offlineExpired = repository.getPlacementDrives()
        assertTrue("Expired cache on network failure must return Error", offlineExpired is Resource.Error)
        assertTrue(offlineExpired.message!!.contains("expired", ignoreCase = true))

        // 3. Empty cache -> Resource.Error (never empty success or fake drives)
        inMemoryCache.isExpiredFlag = false
        inMemoryCache.cachedDrives.clear()
        val offlineEmpty = repository.getPlacementDrives()
        assertTrue("Empty cache on network failure must return Error", offlineEmpty is Resource.Error)
        assertTrue(offlineEmpty.message!!.contains("Network unavailable", ignoreCase = true))
    }

    @Test
    fun placementViewModel_localSearch_avoidsDuplicateCalls_andRefreshesWhenStale() {
        var fakeNow = 10_000L
        server.enqueue(
            MockResponse().setResponseCode(200).setBody(
                """
                [
                  {"id":"d1","university_id":"u1","company_id":"c1","company_name":"Google","job_title":"SDE-1","job_description":"Search","salary_package_ctc":"32 LPA","job_location":"BLR","employment_type":"FULL_TIME","vacancies":5,"status":"APPROVED","application_deadline":"2026-12-01"},
                  {"id":"d2","university_id":"u1","company_id":"c2","company_name":"Amazon","job_title":"Cloud Ops","job_description":"AWS","salary_package_ctc":"18 LPA","job_location":"HYD","employment_type":"FULL_TIME","vacancies":3,"status":"APPROVED","application_deadline":"2026-12-01"}
                ]
                """.trimIndent()
            )
        )
        server.enqueue(
            MockResponse().setResponseCode(200).setBody(
                """
                [
                  {"id":"d3","university_id":"u1","company_id":"c3","company_name":"Nvidia","job_title":"CUDA Engineer","job_description":"GPU","salary_package_ctc":"40 LPA","job_location":"BLR","employment_type":"FULL_TIME","vacancies":2,"status":"APPROVED","application_deadline":"2026-12-10"},
                  {"id":"d1","university_id":"u1","company_id":"c1","company_name":"Google","job_title":"SDE-1","job_description":"Search","salary_package_ctc":"32 LPA","job_location":"BLR","employment_type":"FULL_TIME","vacancies":5,"status":"APPROVED","application_deadline":"2026-12-01"}
                ]
                """.trimIndent()
            )
        )

        val vm = PlacementViewModel(repository, clockMs = { fakeNow })

        // Initial load -> 1 network request
        vm.loadPlacementDrives()
        awaitNotLoading(vm)
        assertEquals(2, vm.drives.value?.data?.size)
        assertEquals(1, server.requestCount)

        // Local search filtering -> 0 extra network requests
        vm.filterDrivesLocally("Amazon")
        assertEquals(1, vm.drives.value?.data?.size)
        assertEquals("Amazon", vm.drives.value?.data?.first()?.resolveCompanyName())
        assertEquals(1, server.requestCount)

        vm.filterDrivesLocally(null)
        assertEquals(2, vm.drives.value?.data?.size)
        assertEquals(1, server.requestCount)

        // Immediate onResume (< 3s) -> 0 extra network requests
        fakeNow += 1_000L
        vm.refreshIfStale(minIntervalMs = 3_000L)
        assertEquals(1, server.requestCount)

        // Return after >= 3s -> fetches newly approved drive from backend
        fakeNow += 3_000L
        vm.refreshIfStale(minIntervalMs = 3_000L)
        awaitNotLoading(vm)
        assertEquals(2, server.requestCount)
        assertEquals("Nvidia", vm.drives.value?.data?.first()?.resolveCompanyName())
    }

    private fun awaitNotLoading(vm: PlacementViewModel) {
        val deadline = System.currentTimeMillis() + 3_000L
        while (System.currentTimeMillis() < deadline) {
            val state = vm.drives.value
            if (state != null && state !is Resource.Loading) return
            Thread.sleep(15)
        }
    }

    private fun createInMemoryContext(): Context {
        val store = mutableMapOf<String, Any?>()
        val editor = Proxy.newProxyInstance(
            SharedPreferences.Editor::class.java.classLoader,
            arrayOf(SharedPreferences.Editor::class.java)
        ) { proxy, method, args ->
            when (method.name) {
                "putString" -> {
                    store[args[0] as String] = args[1]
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
