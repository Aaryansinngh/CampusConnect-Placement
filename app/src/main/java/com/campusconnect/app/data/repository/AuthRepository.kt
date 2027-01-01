package com.campusconnect.app.data.repository

import android.content.Context
import com.campusconnect.app.BuildConfig
import com.campusconnect.app.utils.SafeLog
import com.campusconnect.app.data.firebase.FirebaseManager
import com.campusconnect.app.data.model.DepartmentModel
import com.campusconnect.app.data.model.ForgotPasswordRequest
import com.campusconnect.app.data.model.LoginRequest
import com.campusconnect.app.data.model.RefreshTokenRequest
import com.campusconnect.app.data.model.ResendVerificationRequest
import com.campusconnect.app.data.model.ResetPasswordRequest
import com.campusconnect.app.data.model.VerifyEmailRequest
import com.campusconnect.app.data.model.StudentProfile
import com.campusconnect.app.data.model.StudentRegisterRequest
import com.campusconnect.app.data.model.UniversityModel
import com.campusconnect.app.data.model.User
import com.campusconnect.app.data.remote.ApiClient
import com.campusconnect.app.data.remote.ApiService
import com.campusconnect.app.utils.Resource
import com.campusconnect.app.utils.SessionManager
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import org.json.JSONArray
import org.json.JSONObject
import java.io.IOException

private const val TAG = "AuthRepo"

interface AuthRepository {
    suspend fun login(email: String, pass: String): Resource<User>
    suspend fun signup(request: StudentRegisterRequest): Resource<User>
    suspend fun getUniversities(): Resource<List<UniversityModel>>
    suspend fun getDepartments(
        universityId: String? = null,
        universityCode: String? = null
    ): Resource<List<DepartmentModel>>

    suspend fun getCurrentUser(): User?
    suspend fun getStudentProfile(): StudentProfile?
    suspend fun logout()
    suspend fun forgotPassword(email: String): Resource<String>
    suspend fun resetPassword(token: String, newPassword: String): Resource<String>
    suspend fun resendVerification(email: String): Resource<String>
    suspend fun verifyEmail(token: String): Resource<String>
    suspend fun switchDemoRole(role: String): Resource<User>
}

class AuthRepositoryImpl internal constructor(
    private val sessionManager: SessionManager,
    private val apiService: ApiService,
    private val firebaseSyncLogin: suspend (String, String) -> Unit = { email, pass ->
        FirebaseManager.loginUser(email, pass)
    },
    private val firebaseLogout: () -> Unit = { FirebaseManager.auth.signOut() }
) : AuthRepository {

    constructor(context: Context) : this(
        sessionManager = SessionManager(context.applicationContext),
        apiService = ApiClient.getService(context.applicationContext)
    )

    override suspend fun login(email: String, pass: String): Resource<User> = withContext(Dispatchers.IO) {
        val trimmedEmail = email.trim()
        if (trimmedEmail.isBlank() || pass.isBlank()) {
            return@withContext Resource.Error("Email and password cannot be empty.")
        }

        try {
            SafeLog.d(TAG, "login: authenticating $trimmedEmail against FastAPI backend")
            val response = apiService.login(LoginRequest(trimmedEmail, pass))

            if (!response.isSuccessful) {
                sessionManager.logout()
                val errorMessage = mapHttpError(
                    code = response.code(),
                    errorBody = response.errorBody()?.string(),
                    fallback = "Authentication failed (HTTP ${response.code()})."
                )
                SafeLog.w(TAG, "login: FastAPI rejected login with HTTP ${response.code()}: $errorMessage")
                return@withContext Resource.Error(errorMessage)
            }

            val tokenBody = response.body()
            if (tokenBody == null || tokenBody.accessToken.isBlank()) {
                sessionManager.logout()
                SafeLog.e(TAG, "login: empty token response from backend")
                return@withContext Resource.Error("Authentication server returned an invalid token response.")
            }

            // Persist FastAPI JWT tokens before calling /auth/me so AuthInterceptor attaches Bearer token
            sessionManager.saveAuthTokens(tokenBody.accessToken, tokenBody.refreshToken)

            val meResponse = apiService.getCurrentUser()
            if (!meResponse.isSuccessful || meResponse.body() == null) {
                sessionManager.logout()
                val errorMessage = mapHttpError(
                    code = meResponse.code(),
                    errorBody = meResponse.errorBody()?.string(),
                    fallback = "Failed to load account profile (HTTP ${meResponse.code()})."
                )
                SafeLog.e(TAG, "login: /auth/me failed with HTTP ${meResponse.code()}")
                return@withContext Resource.Error(errorMessage)
            }

            val me = meResponse.body()!!
            val loggedInUser = User(
                uid = me.id,
                name = me.student?.fullName ?: me.email.substringBefore("@"),
                email = me.email,
                role = me.role,
                studentId = me.student?.registrationNumber ?: ""
            )
            val studentProfile = me.student?.copy(
                userId = me.id,
                universityId = me.universityId ?: ""
            )

            sessionManager.saveUser(loggedInUser)
            if (studentProfile != null) {
                sessionManager.saveStudentProfile(studentProfile)
            }
            SafeLog.i(TAG, "login: FastAPI JWT login succeeded for ${me.email} (role=${me.role})")

            // Best-effort Firebase Auth sync for Storage/Firestore without overriding FastAPI session
            try {
                firebaseSyncLogin(trimmedEmail, pass)
            } catch (e: Exception) {
                SafeLog.d(TAG, "login: optional Firebase sync skipped: ${e.message}")
            }

            return@withContext Resource.Success(loggedInUser)
        } catch (e: Exception) {
            sessionManager.logout()
            SafeLog.e(TAG, "login: FastAPI backend unavailable or error - ${e.javaClass.simpleName}: ${e.message}", e)
            return@withContext Resource.Error(
                "Unable to connect to CampusConnect server. Check your connection and try again."
            )
        }
    }

    override suspend fun signup(request: StudentRegisterRequest): Resource<User> = withContext(Dispatchers.IO) {
        val normalized = request.copy(
            email = request.email.trim(),
            fullName = request.fullName.trim(),
            universityCode = request.universityCode.trim().uppercase(),
            departmentCode = request.departmentCode.trim().uppercase(),
            registrationNumber = request.registrationNumber.trim(),
            degree = request.degree.trim().ifBlank { "B.Tech" },
            phoneNumber = request.phoneNumber?.trim()?.takeIf { it.isNotBlank() }
        )

        if (normalized.fullName.length < 2) {
            return@withContext Resource.Error("Full name must be at least 2 characters.")
        }
        if (normalized.email.isBlank()) {
            return@withContext Resource.Error("Email address is required.")
        }
        if (normalized.password.length < 6) {
            return@withContext Resource.Error("Password must be at least 6 characters.")
        }
        if (normalized.universityCode.length < 2) {
            return@withContext Resource.Error("Please select a valid university.")
        }
        if (normalized.departmentCode.length < 2) {
            return@withContext Resource.Error("Please select a valid department.")
        }
        if (normalized.registrationNumber.length < 2) {
            return@withContext Resource.Error("Student registration number must be at least 2 characters.")
        }
        if (normalized.currentCgpa < 0.0 || normalized.currentCgpa > 10.0) {
            return@withContext Resource.Error("CGPA must be between 0.0 and 10.0.")
        }
        if (normalized.activeBacklogs < 0) {
            return@withContext Resource.Error("Active backlogs cannot be negative.")
        }

        try {
            SafeLog.d(TAG, "signup: registering ${normalized.email} at ${normalized.universityCode}/${normalized.departmentCode}")
            val regResponse = apiService.registerStudent(normalized)

            if (!regResponse.isSuccessful || regResponse.body() == null) {
                sessionManager.logout()
                val errorMessage = mapHttpError(
                    code = regResponse.code(),
                    errorBody = regResponse.errorBody()?.string(),
                    fallback = "Registration failed (HTTP ${regResponse.code()})."
                )
                SafeLog.w(TAG, "signup: FastAPI rejected registration (${regResponse.code()}): $errorMessage")
                return@withContext Resource.Error(errorMessage)
            }

            val regBody = regResponse.body()!!
            SafeLog.i(TAG, "signup: backend registration succeeded (${regResponse.code()}); email verification required before login")
            sessionManager.logout()

            return@withContext Resource.Success(
                User(
                    uid = regBody.id,
                    name = normalized.fullName,
                    email = regBody.email,
                    role = regBody.role,
                    studentId = normalized.registrationNumber
                )
            )
        } catch (e: Exception) {
            sessionManager.logout()
            SafeLog.e(TAG, "signup: FastAPI registration error - ${e.javaClass.simpleName}: ${e.message}", e)
            return@withContext Resource.Error(
                "Unable to connect to CampusConnect server for registration. Check your connection and try again."
            )
        }
    }

    override suspend fun getUniversities(): Resource<List<UniversityModel>> = withContext(Dispatchers.IO) {
        try {
            val response = apiService.getUniversities()
            if (response.isSuccessful && response.body() != null) {
                return@withContext Resource.Success(response.body()!!)
            }
            val msg = mapHttpError(
                code = response.code(),
                errorBody = response.errorBody()?.string(),
                fallback = "Failed to load universities (HTTP ${response.code()})."
            )
            Resource.Error(msg)
        } catch (e: Exception) {
            SafeLog.e(TAG, "getUniversities: ${e.javaClass.simpleName}: ${e.message}", e)
            Resource.Error("Unable to load universities. Check your connection to the backend.")
        }
    }

    override suspend fun getDepartments(
        universityId: String?,
        universityCode: String?
    ): Resource<List<DepartmentModel>> = withContext(Dispatchers.IO) {
        try {
            val response = apiService.getDepartments(universityId, universityCode)
            if (response.isSuccessful && response.body() != null) {
                return@withContext Resource.Success(response.body()!!)
            }
            val msg = mapHttpError(
                code = response.code(),
                errorBody = response.errorBody()?.string(),
                fallback = "Failed to load departments (HTTP ${response.code()})."
            )
            Resource.Error(msg)
        } catch (e: Exception) {
            SafeLog.e(TAG, "getDepartments: ${e.javaClass.simpleName}: ${e.message}", e)
            Resource.Error("Unable to load departments. Check your connection to the backend.")
        }
    }

    override suspend fun getCurrentUser(): User? = withContext(Dispatchers.IO) {
        val cachedUser = sessionManager.getUser() ?: return@withContext null
        val accessToken = sessionManager.getAccessToken()
        val refreshToken = sessionManager.getRefreshToken()
        if (accessToken.isNullOrBlank() || refreshToken.isNullOrBlank()) {
            sessionManager.logout()
            return@withContext null
        }

        return@withContext try {
            val meResponse = apiService.getCurrentUser()
            when {
                meResponse.isSuccessful && meResponse.body() != null -> {
                    val me = meResponse.body()!!
                    val verifiedUser = User(
                        uid = me.id,
                        name = me.student?.fullName ?: me.email.substringBefore("@"),
                        email = me.email,
                        role = me.role,
                        studentId = me.student?.registrationNumber ?: ""
                    )
                    val studentProfile = me.student?.copy(
                        userId = me.id,
                        universityId = me.universityId ?: ""
                    )
                    sessionManager.saveUser(verifiedUser)
                    if (studentProfile != null) {
                        sessionManager.saveStudentProfile(studentProfile)
                    }
                    verifiedUser
                }
                meResponse.code() == 401 || meResponse.code() == 403 -> {
                    SafeLog.w(TAG, "getCurrentUser: backend rejected session (${meResponse.code()}); clearing session")
                    sessionManager.logout()
                    null
                }
                else -> {
                    SafeLog.w(TAG, "getCurrentUser: transient HTTP ${meResponse.code()}; retaining cached user")
                    cachedUser
                }
            }
        } catch (e: IOException) {
            SafeLog.d(TAG, "getCurrentUser: offline (${e.javaClass.simpleName}); using cached session")
            cachedUser
        } catch (e: Exception) {
            SafeLog.e(TAG, "getCurrentUser: unexpected error (${e.javaClass.simpleName}); clearing session")
            sessionManager.logout()
            null
        }
    }

    override suspend fun getStudentProfile(): StudentProfile? {
        return sessionManager.getStudentProfile()
    }

    override suspend fun logout() = withContext(Dispatchers.IO) {
        try {
            val refreshToken = sessionManager.getRefreshToken()
            apiService.logout(refreshToken?.takeIf { it.isNotBlank() }?.let { RefreshTokenRequest(it) })
        } catch (e: Exception) {
            SafeLog.d(TAG, "logout: backend logout skipped (${e.message})")
        }
        try {
            firebaseLogout()
        } catch (e: Exception) {
            SafeLog.d(TAG, "logout: Firebase signOut skipped (${e.message})")
        }
        sessionManager.logout()
    }

    override suspend fun forgotPassword(email: String): Resource<String> = withContext(Dispatchers.IO) {
        val trimmedEmail = email.trim()
        if (trimmedEmail.isBlank()) {
            return@withContext Resource.Error("Email address is required.")
        }
        try {
            val response = apiService.forgotPassword(ForgotPasswordRequest(trimmedEmail))
            if (response.isSuccessful) {
                val msg = response.body()?.message
                    ?: "If an account with that email exists, a password reset link has been sent."
                Resource.Success(msg)
            } else {
                Resource.Error(
                    mapHttpError(
                        code = response.code(),
                        errorBody = response.errorBody()?.string(),
                        fallback = "Unable to send reset link (HTTP ${response.code()})."
                    )
                )
            }
        } catch (e: IOException) {
            Resource.Error("Cannot reach server. Please check your connection.")
        } catch (e: Exception) {
            Resource.Error("Unexpected error: ${e.message ?: "unknown"}")
        }
    }

    override suspend fun resetPassword(token: String, newPassword: String): Resource<String> = withContext(Dispatchers.IO) {
        val trimmedToken = token.trim()
        if (trimmedToken.length < 16) {
            return@withContext Resource.Error("Please enter a valid reset token.")
        }
        if (newPassword.length < 8) {
            return@withContext Resource.Error("New password must be at least 8 characters.")
        }
        try {
            val response = apiService.resetPassword(ResetPasswordRequest(trimmedToken, newPassword))
            if (response.isSuccessful) {
                val msg = response.body()?.message
                    ?: "Password has been reset successfully. Please sign in with your new password."
                Resource.Success(msg)
            } else {
                Resource.Error(
                    mapHttpError(
                        code = response.code(),
                        errorBody = response.errorBody()?.string(),
                        fallback = "Unable to reset password (HTTP ${response.code()})."
                    )
                )
            }
        } catch (e: IOException) {
            Resource.Error("Cannot reach server. Please check your connection.")
        } catch (e: Exception) {
            Resource.Error("Unexpected error: ${e.message ?: "unknown"}")
        }
    }

    override suspend fun resendVerification(email: String): Resource<String> = withContext(Dispatchers.IO) {
        val trimmedEmail = email.trim()
        if (trimmedEmail.isBlank()) {
            return@withContext Resource.Error("Email address is required.")
        }
        try {
            val response = apiService.resendVerification(ResendVerificationRequest(trimmedEmail))
            if (response.isSuccessful) {
                val msg = response.body()?.message
                    ?: "If an unverified account with that email exists, a verification email has been sent."
                Resource.Success(msg)
            } else {
                Resource.Error(
                    mapHttpError(
                        code = response.code(),
                        errorBody = response.errorBody()?.string(),
                        fallback = "Unable to resend verification email (HTTP ${response.code()})."
                    )
                )
            }
        } catch (e: IOException) {
            Resource.Error("Cannot reach server. Please check your connection.")
        } catch (e: Exception) {
            Resource.Error("Unexpected error: ${e.message ?: "unknown"}")
        }
    }

    override suspend fun verifyEmail(token: String): Resource<String> = withContext(Dispatchers.IO) {
        val trimmedToken = token.trim()
        if (trimmedToken.length < 16) {
            return@withContext Resource.Error("Please enter a valid verification token.")
        }
        try {
            val response = apiService.verifyEmail(VerifyEmailRequest(trimmedToken))
            if (response.isSuccessful) {
                val msg = response.body()?.message
                    ?: "Email verified successfully. You may now sign in."
                Resource.Success(msg)
            } else {
                Resource.Error(
                    mapHttpError(
                        code = response.code(),
                        errorBody = response.errorBody()?.string(),
                        fallback = "Unable to verify email (HTTP ${response.code()})."
                    )
                )
            }
        } catch (e: IOException) {
            Resource.Error("Cannot reach server. Please check your connection.")
        } catch (e: Exception) {
            Resource.Error("Unexpected error: ${e.message ?: "unknown"}")
        }
    }

    override suspend fun switchDemoRole(role: String): Resource<User> {
        if (!BuildConfig.DEBUG) {
            return Resource.Error("Demo login is disabled in release builds.")
        }
        val credentials = DemoCredentials.ACCOUNTS[role]
        if (credentials == null) {
            SafeLog.w(TAG, "switchDemoRole: no backend demo credentials configured for role=$role")
            return Resource.Error("No backend demo credentials configured for role '$role'.")
        }
        SafeLog.i(TAG, "switchDemoRole: authenticating demo account ${credentials.first} for role=$role")
        return login(credentials.first, credentials.second)
    }

    private fun mapHttpError(code: Int, errorBody: String?, fallback: String): String {
        val detail = extractErrorDetail(errorBody)
        return when (code) {
            400 -> detail ?: "Invalid request. Please review your input."
            401 -> detail ?: "Invalid email or password."
            403 -> detail ?: "Access denied or account deactivated."
            404 -> detail ?: "Selected university or department was not found."
            409 -> detail ?: "An account or record with these details already exists."
            422 -> detail ?: "Please check all required fields and try again."
            429 -> detail ?: "Too many attempts. Please wait a minute and try again."
            else -> detail ?: fallback
        }
    }

    private fun extractErrorDetail(errorBody: String?): String? {
        if (errorBody.isNullOrBlank()) return null
        return try {
            val json = JSONObject(errorBody)
            val detailValue = json.opt("detail")
            when (detailValue) {
                is String -> detailValue.takeIf { it.isNotBlank() }
                is JSONArray -> {
                    val messages = mutableListOf<String>()
                    for (i in 0 until detailValue.length()) {
                        val item = detailValue.optJSONObject(i) ?: continue
                        val msg = item.optString("msg").takeIf { it.isNotBlank() } ?: continue
                        val loc = item.optJSONArray("loc")
                        val field = if (loc != null && loc.length() > 0) {
                            loc.optString(loc.length() - 1)
                        } else ""
                        messages.add(if (field.isNotBlank() && field != "body") "$field: $msg" else msg)
                    }
                    messages.joinToString("; ").takeIf { it.isNotBlank() }
                }
                else -> json.optString("message").takeIf { it.isNotBlank() }
            }
        } catch (_: Exception) {
            null
        }
    }
}
