package com.campusconnect.app

import android.content.Context
import android.content.ContextWrapper
import android.content.SharedPreferences
import com.campusconnect.app.data.model.PlacementDriveModel
import com.campusconnect.app.data.model.StudentRegisterRequest
import com.campusconnect.app.data.model.User
import com.campusconnect.app.data.remote.ApiService
import com.campusconnect.app.data.remote.AuthInterceptor
import com.campusconnect.app.data.repository.AuthRepositoryImpl
import com.campusconnect.app.utils.Resource
import com.campusconnect.app.utils.SessionManager
import com.google.gson.Gson
import com.google.gson.reflect.TypeToken
import kotlinx.coroutines.runBlocking
import okhttp3.OkHttpClient
import okhttp3.mockwebserver.MockResponse
import okhttp3.mockwebserver.MockWebServer
import org.junit.After
import org.junit.Assert.*
import org.junit.Before
import org.junit.Test
import retrofit2.Retrofit
import retrofit2.converter.gson.GsonConverterFactory
import java.lang.reflect.Proxy

class AuthRepositoryTest {

    private lateinit var server: MockWebServer
    private lateinit var sessionManager: SessionManager
    private lateinit var apiService: ApiService
    private lateinit var authRepository: AuthRepositoryImpl

    @Before
    fun setup() {
        server = MockWebServer()
        server.start()

        sessionManager = SessionManager(createInMemoryContext())

        val okHttp = OkHttpClient.Builder()
            .addInterceptor(AuthInterceptor(sessionManager))
            .build()

        apiService = Retrofit.Builder()
            .baseUrl(server.url("/api/"))
            .client(okHttp)
            .addConverterFactory(GsonConverterFactory.create())
            .build()
            .create(ApiService::class.java)

        authRepository = AuthRepositoryImpl(
            sessionManager = sessionManager,
            apiService = apiService,
            firebaseSyncLogin = { _, _ -> /* skipped in JVM unit test */ },
            firebaseLogout = {}
        )
    }

    @After
    fun tearDown() {
        server.shutdown()
    }

    @Test
    fun loginSuccess_persistsJwt_andAuthInterceptorSendsBearerToken() = runBlocking {
        val fakeJwt = "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJzdWIiOiJ1MSIsInJvbGUiOiJTVFVERU5UIn0.sig"
        val fakeRefresh = "refresh.token.value"

        server.enqueue(
            MockResponse()
                .setResponseCode(200)
                .setBody("""{"access_token":"$fakeJwt","refresh_token":"$fakeRefresh","token_type":"bearer","expires_in":3600}""")
        )
        server.enqueue(
            MockResponse()
                .setResponseCode(200)
                .setBody(
                    """
                    {
                      "id": "user-123",
                      "email": "alex.cs@apex.edu",
                      "role": "STUDENT",
                      "university_id": "univ-1",
                      "is_active": true,
                      "is_verified": true,
                      "student": {
                        "id": "stu-123",
                        "full_name": "Alex Johnson",
                        "registration_number": "2026-CS-001",
                        "department_id": "dept-cse",
                        "degree": "B.Tech",
                        "graduation_year": 2026,
                        "current_cgpa": 9.4,
                        "active_backlogs": 0,
                        "skills": ["Python"],
                        "is_verified": true
                      }
                    }
                    """.trimIndent()
                )
        )
        server.enqueue(
            MockResponse()
                .setResponseCode(200)
                .setBody(
                    """
                    {
                      "id": "user-123",
                      "email": "alex.cs@apex.edu",
                      "role": "STUDENT",
                      "university_id": "univ-1",
                      "is_active": true,
                      "is_verified": true
                    }
                    """.trimIndent()
                )
        )
        server.enqueue(MockResponse().setResponseCode(200).setBody("[]"))

        val result = authRepository.login("alex.cs@apex.edu", "Student123!")

        assertTrue("Expected Resource.Success", result is Resource.Success)
        assertEquals("alex.cs@apex.edu", result.data?.email)
        assertEquals(fakeJwt, sessionManager.getAccessToken())
        assertEquals(fakeRefresh, sessionManager.getRefreshToken())
        assertNotNull(authRepository.getCurrentUser())

        val loginReq = server.takeRequest()
        assertEquals("/api/auth/login", loginReq.path)
        assertNull(loginReq.getHeader("Authorization"))

        val meReq = server.takeRequest()
        assertEquals("/api/auth/me", meReq.path)
        assertEquals("Bearer $fakeJwt", meReq.getHeader("Authorization"))

        val verifyMeReq = server.takeRequest()
        assertEquals("/api/auth/me", verifyMeReq.path)
        assertEquals("Bearer $fakeJwt", verifyMeReq.getHeader("Authorization"))

        val drivesRes = apiService.getPlacementDrives()
        assertTrue(drivesRes.isSuccessful)
        val drivesReq = server.takeRequest()
        assertEquals("/api/placement-drives", drivesReq.path)
        assertEquals("Bearer $fakeJwt", drivesReq.getHeader("Authorization"))
    }

    @Test
    fun signupSuccess_registersStudent_thenAutoLoginsAndPersistsJwt() = runBlocking {
        val regJwt = "jwt.after.registration"
        val regRefresh = "refresh.after.registration"

        // 1. POST /api/auth/register/student -> 201 Created (no JWT returned)
        server.enqueue(
            MockResponse()
                .setResponseCode(201)
                .setBody(
                    """
                    {
                      "id": "user-new-1",
                      "email": "new.student@apex.edu",
                      "role": "STUDENT",
                      "university_id": "univ-ait",
                      "is_active": true,
                      "is_verified": false
                    }
                    """.trimIndent()
                )
        )
        // 2. Automatic POST /api/auth/login -> 200 OK
        server.enqueue(
            MockResponse()
                .setResponseCode(200)
                .setBody("""{"access_token":"$regJwt","refresh_token":"$regRefresh","token_type":"bearer","expires_in":3600}""")
        )
        // 3. Automatic GET /api/auth/me -> 200 OK
        server.enqueue(
            MockResponse()
                .setResponseCode(200)
                .setBody(
                    """
                    {
                      "id": "user-new-1",
                      "email": "new.student@apex.edu",
                      "role": "STUDENT",
                      "university_id": "univ-ait",
                      "is_active": true,
                      "is_verified": false,
                      "student": {
                        "id": "stu-new-1",
                        "full_name": "New Student",
                        "registration_number": "2026-CS-999",
                        "department_id": "dept-cse",
                        "degree": "B.Tech",
                        "graduation_year": 2026,
                        "current_cgpa": 8.7,
                        "active_backlogs": 0,
                        "skills": [],
                        "is_verified": false
                      }
                    }
                    """.trimIndent()
                )
        )

        val req = StudentRegisterRequest(
            email = "new.student@apex.edu",
            password = "StrongPass123!",
            fullName = "New Student",
            universityCode = "ait",
            departmentCode = "cse",
            registrationNumber = "2026-CS-999",
            graduationYear = 2026,
            currentCgpa = 8.7
        )

        val result = authRepository.signup(req)

        assertTrue("Expected Resource.Success after register+login", result is Resource.Success)
        assertEquals("STUDENT", result.data?.role)
        assertEquals("2026-CS-999", result.data?.studentId)
        assertEquals(regJwt, sessionManager.getAccessToken())
        assertEquals(regRefresh, sessionManager.getRefreshToken())
        assertEquals(8.7, authRepository.getStudentProfile()?.currentCgpa ?: 0.0, 0.001)

        val regHttpReq = server.takeRequest()
        assertEquals("/api/auth/register/student", regHttpReq.path)
        val regBody = regHttpReq.body.readUtf8()
        assertTrue(regBody.contains("\"university_code\":\"AIT\""))
        assertTrue(regBody.contains("\"department_code\":\"CSE\""))

        val loginHttpReq = server.takeRequest()
        assertEquals("/api/auth/login", loginHttpReq.path)

        val meHttpReq = server.takeRequest()
        assertEquals("/api/auth/me", meHttpReq.path)
        assertEquals("Bearer $regJwt", meHttpReq.getHeader("Authorization"))
    }

    @Test
    fun signupDuplicateEmail_returnsError_andDoesNotAutoLogin() = runBlocking {
        server.enqueue(
            MockResponse()
                .setResponseCode(400)
                .setBody("""{"detail":"An account with this email address already exists."}""")
        )

        val result = authRepository.signup(
            StudentRegisterRequest(
                email = "alex.cs@apex.edu",
                password = "Password123!",
                fullName = "Duplicate User",
                universityCode = "AIT",
                departmentCode = "CSE",
                registrationNumber = "2026-CS-888",
                graduationYear = 2026,
                currentCgpa = 8.0
            )
        )

        assertTrue(result is Resource.Error)
        assertEquals("An account with this email address already exists.", result.message)
        assertNull(sessionManager.getAccessToken())
        assertEquals(1, server.requestCount)
    }

    @Test
    fun signupInvalidData_422And404_surfacesReadableErrors() = runBlocking {
        // Local validation guard (CGPA > 10.0)
        val clientInvalid = authRepository.signup(
            StudentRegisterRequest(
                email = "bad@apex.edu",
                password = "Password123!",
                fullName = "Bad Cgpa",
                universityCode = "AIT",
                departmentCode = "CSE",
                registrationNumber = "REG-1",
                graduationYear = 2026,
                currentCgpa = 11.5
            )
        )
        assertTrue(clientInvalid is Resource.Error)
        assertEquals(0, server.requestCount)

        // Backend 422 array detail parsing
        server.enqueue(
            MockResponse()
                .setResponseCode(422)
                .setBody("""{"detail":[{"loc":["body","email"],"msg":"value is not a valid email address","type":"value_error"}]}""")
        )
        val server422 = authRepository.signup(
            StudentRegisterRequest(
                email = "invalid-email",
                password = "Password123!",
                fullName = "Bad Email",
                universityCode = "AIT",
                departmentCode = "CSE",
                registrationNumber = "REG-2",
                graduationYear = 2026,
                currentCgpa = 8.0
            )
        )
        assertTrue(server422 is Resource.Error)
        assertTrue(server422.message?.contains("email: value is not a valid email address") == true)

        // Backend 404 unknown university/department
        server.enqueue(
            MockResponse()
                .setResponseCode(404)
                .setBody("""{"detail":"University with code 'NOPE' not found."}""")
        )
        val server404 = authRepository.signup(
            StudentRegisterRequest(
                email = "valid@apex.edu",
                password = "Password123!",
                fullName = "No Univ",
                universityCode = "NOPE",
                departmentCode = "CSE",
                registrationNumber = "REG-3",
                graduationYear = 2026,
                currentCgpa = 8.0
            )
        )
        assertTrue(server404 is Resource.Error)
        assertEquals("University with code 'NOPE' not found.", server404.message)
    }

    @Test
    fun universityAndDepartmentEndpoints_fetchPublicOptionsForSignup() = runBlocking {
        server.enqueue(
            MockResponse()
                .setResponseCode(200)
                .setBody("""[{"id":"u1","name":"Apex Institute of Technology","code":"AIT"}]""")
        )
        server.enqueue(
            MockResponse()
                .setResponseCode(200)
                .setBody("""[{"id":"d1","university_id":"u1","code":"CSE","name":"Computer Science & Engineering"}]""")
        )

        val univRes = authRepository.getUniversities()
        assertTrue(univRes is Resource.Success)
        assertEquals("AIT", univRes.data?.firstOrNull()?.code)

        val deptRes = authRepository.getDepartments(universityId = "u1")
        assertTrue(deptRes is Resource.Success)
        assertEquals("CSE", deptRes.data?.firstOrNull()?.code)

        assertEquals("/api/admin/universities", server.takeRequest().path)
        assertEquals("/api/admin/departments?university_id=u1", server.takeRequest().path)
    }

    @Test
    fun switchDemoRole_authenticatesWithRealSeededCredentialsAndPersistsJwt() = runBlocking {
        val tpoJwt = "tpo.real.jwt.token"

        server.enqueue(
            MockResponse()
                .setResponseCode(200)
                .setBody("""{"access_token":"$tpoJwt","refresh_token":"tpo.refresh","token_type":"bearer","expires_in":3600}""")
        )
        server.enqueue(
            MockResponse()
                .setResponseCode(200)
                .setBody("""{"id":"tpo-1","email":"tpo@apex.edu","role":"TPO_ADMIN","university_id":"u1","is_active":true,"is_verified":true}""")
        )

        val result = authRepository.switchDemoRole(User.ROLE_TPO_ADMIN)

        assertTrue(result is Resource.Success)
        assertEquals(User.ROLE_TPO_ADMIN, result.data?.role)
        assertEquals(tpoJwt, sessionManager.getAccessToken())

        val loginReq = server.takeRequest()
        assertEquals("/api/auth/login", loginReq.path)
        assertTrue(loginReq.body.readUtf8().contains("tpo@apex.edu"))

        val meReq = server.takeRequest()
        assertEquals("/api/auth/me", meReq.path)
        assertEquals("Bearer $tpoJwt", meReq.getHeader("Authorization"))

        // Unsupported role without seeded backend credentials must fail cleanly, not fabricate a session
        val unsupported = authRepository.switchDemoRole(User.ROLE_CLUB_ADMIN)
        assertTrue(unsupported is Resource.Error)
    }

    @Test
    fun loginInvalidCredentials_returnsError_andDoesNotPersistSession() = runBlocking {
        sessionManager.saveAuthTokens("old-token", "old-refresh")

        server.enqueue(
            MockResponse()
                .setResponseCode(401)
                .setBody("""{"detail":"Invalid email or password."}""")
        )

        val result = authRepository.login("alex.cs@apex.edu", "WrongPass!")

        assertTrue("Expected Resource.Error", result is Resource.Error)
        assertEquals("Invalid email or password.", result.message)
        assertNull(sessionManager.getAccessToken())
        assertNull(authRepository.getCurrentUser())
    }

    @Test
    fun loginBackendUnavailable_returnsError_andDoesNotCreateFakeSession() = runBlocking {
        server.shutdown()

        val result = authRepository.login("alex.cs@apex.edu", "Student123!")

        assertTrue("Expected Resource.Error when backend is unreachable", result is Resource.Error)
        assertNull(sessionManager.getAccessToken())
        assertNull(sessionManager.getUser())
        assertNull(authRepository.getCurrentUser())
    }

    @Test
    fun placementDriveModel_handlesNullCompanyLogoAndNullCompanyNameSafely() {
        val json = """
            [
              {
                "id": "d1",
                "university_id": "u1",
                "company_id": "c1",
                "company_name": null,
                "company_logo_url": null,
                "job_title": "SDE-1",
                "job_description": "Backend engineering",
                "salary_package_ctc": "20 LPA",
                "job_location": "Bangalore",
                "employment_type": "FULL_TIME",
                "vacancies": 5,
                "status": "APPROVED",
                "application_deadline": "2026-12-31T00:00:00Z"
              },
              {
                "id": "d2",
                "university_id": "u1",
                "company_id": "c2",
                "company_name": "Acme Corp",
                "company_logo_url": "https://example.com/logo.png",
                "job_title": "ML Engineer",
                "job_description": "ML systems",
                "salary_package_ctc": "25 LPA",
                "job_location": "Remote",
                "employment_type": "FULL_TIME",
                "vacancies": 2,
                "status": "APPROVED",
                "application_deadline": "2026-12-31T00:00:00Z"
              }
            ]
        """.trimIndent()

        val type = object : TypeToken<List<PlacementDriveModel>>() {}.type
        val drives: List<PlacementDriveModel> = Gson().fromJson(json, type)

        assertEquals(2, drives.size)
        assertEquals("Technology Partner", drives[0].resolveCompanyName())
        assertTrue(drives[0].companyLogoUrl.isNullOrBlank())
        assertEquals("Acme Corp", drives[1].resolveCompanyName())
        assertEquals("https://example.com/logo.png", drives[1].companyLogoUrl)
    }

    @Test
    fun forgotPassword_returnsSuccessMessage() = runBlocking {
        server.enqueue(
            MockResponse()
                .setResponseCode(200)
                .setBody("""{"message":"If an account with that email exists, a password reset link has been sent."}""")
        )

        val res = authRepository.forgotPassword("alex.cs@apex.edu")
        assertTrue(res is Resource.Success)
        assertTrue((res as Resource.Success).data!!.contains("password reset link"))

        val recorded = server.takeRequest()
        assertEquals("/api/auth/forgot-password", recorded.path)
        assertEquals("POST", recorded.method)
    }

    @Test
    fun resetPassword_successAndInvalidTokenError() = runBlocking {
        server.enqueue(
            MockResponse()
                .setResponseCode(200)
                .setBody("""{"message":"Password has been reset successfully."}""")
        )

        val ok = authRepository.resetPassword("valid-token-1234567890", "NewStrongPass!1")
        assertTrue(ok is Resource.Success)

        server.enqueue(
            MockResponse()
                .setResponseCode(400)
                .setBody("""{"detail":"Invalid or expired password reset token."}""")
        )

        val bad = authRepository.resetPassword("expired-token-1234567890", "NewStrongPass!1")
        assertTrue(bad is Resource.Error)
        assertEquals("Invalid or expired password reset token.", (bad as Resource.Error).message)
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
