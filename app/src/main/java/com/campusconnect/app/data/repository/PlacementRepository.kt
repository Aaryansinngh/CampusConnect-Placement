package com.campusconnect.app.data.repository

import android.content.Context
import android.net.Uri
import com.campusconnect.app.utils.SafeLog as Log
import com.campusconnect.app.data.firebase.FirebaseManager
import com.campusconnect.app.data.model.*
import com.campusconnect.app.data.remote.ApiClient
import com.campusconnect.app.data.remote.ApiService
import com.campusconnect.app.utils.Resource
import com.campusconnect.app.utils.SessionManager
import com.google.gson.Gson
import com.google.gson.JsonParseException
import com.google.gson.JsonSyntaxException
import com.google.gson.reflect.TypeToken
import com.google.gson.stream.MalformedJsonException
import kotlinx.coroutines.CoroutineDispatcher
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import java.io.IOException

private const val TAG = "PlacementRepo"

interface PlacementRepository {
    suspend fun getPlacementDrives(query: String? = null): Resource<List<PlacementDriveModel>>
    suspend fun getPlacementDriveById(driveId: String): Resource<PlacementDriveModel>
    suspend fun checkEligibility(driveId: String): Resource<EligibilityCheckResult>
    suspend fun applyForDrive(driveId: String): Resource<ApplicationModel>
    suspend fun getMyApplications(): Resource<List<ApplicationModel>>
    suspend fun withdrawApplication(applicationId: String, reason: String? = null): Resource<ApplicationModel>
    suspend fun getStudentProfile(): Resource<StudentProfile>
    suspend fun updateStudentProfile(phone: String?, resumeUrl: String?, skills: List<String>?): Resource<StudentProfile>
    suspend fun uploadResume(fileUri: Uri, fileName: String): Resource<String>
    suspend fun getAnnouncements(): Resource<List<AnnouncementModel>>
    suspend fun getRoundsForDrive(driveId: String): Resource<List<RecruitmentRoundModel>>
    suspend fun getSlotsForRound(roundId: String): Resource<List<InterviewSlotModel>>
    suspend fun bookSlot(slotId: String, applicationId: String, notes: String? = null): Resource<InterviewBookingModel>
    suspend fun getMyBookings(): Resource<List<InterviewBookingModel>>
    suspend fun cancelBooking(bookingId: String): Resource<InterviewBookingModel>
}

internal interface PlacementDriveCache {
    suspend fun syncDrives(drives: List<PlacementDriveModel>, universityId: String?)
    suspend fun getCachedDrives(universityId: String?): FirebaseManager.CachedDrivesResult
}

private class HybridPlacementDriveCache(context: Context) : PlacementDriveCache {
    private val prefs = context.applicationContext.getSharedPreferences(
        "campus_connect_drive_cache",
        Context.MODE_PRIVATE
    )
    private val gson = Gson()
    private val listType = object : TypeToken<List<PlacementDriveModel>>() {}.type

    override suspend fun syncDrives(drives: List<PlacementDriveModel>, universityId: String?) {
        // Persist verified backend snapshot locally (authoritative offline cache for FastAPI users)
        val now = System.currentTimeMillis()
        prefs.edit()
            .putString(KEY_DRIVES_JSON, gson.toJson(drives))
            .putString(KEY_UNIVERSITY_ID, universityId ?: "")
            .putLong(KEY_CACHED_AT, now)
            .commit()

        // Also mirror to Firestore when Firebase Auth & rules permit
        try {
            FirebaseManager.syncPlacementDrivesToFirestore(drives, universityId)
        } catch (e: Exception) {
            Log.w(TAG, "Firestore cache mirror skipped (${e.message})")
        }
    }

    override suspend fun getCachedDrives(universityId: String?): FirebaseManager.CachedDrivesResult {
        try {
            val fbResult = FirebaseManager.getCachedPlacementDrives(universityId)
            if (fbResult.drives.isNotEmpty() && !fbResult.isExpired) {
                return fbResult
            }
        } catch (e: Exception) {
            Log.d(TAG, "Firestore cache read unavailable (${e.message}); checking local drive cache")
        }

        val json = prefs.getString(KEY_DRIVES_JSON, null)
            ?: return FirebaseManager.CachedDrivesResult(emptyList(), cachedAt = null, isExpired = false)
        val cachedAt = prefs.getLong(KEY_CACHED_AT, 0L)
        val cachedUniv = prefs.getString(KEY_UNIVERSITY_ID, "") ?: ""
        if (!universityId.isNullOrBlank() && cachedUniv.isNotBlank() && cachedUniv != universityId) {
            return FirebaseManager.CachedDrivesResult(emptyList(), cachedAt = cachedAt, isExpired = false)
        }
        val now = System.currentTimeMillis()
        if (cachedAt <= 0L || (now - cachedAt) > FirebaseManager.DRIVES_CACHE_TTL_MS) {
            return FirebaseManager.CachedDrivesResult(emptyList(), cachedAt = cachedAt, isExpired = true)
        }
        val drives: List<PlacementDriveModel> = try {
            gson.fromJson(json, listType) ?: emptyList()
        } catch (_: Exception) {
            emptyList()
        }
        val activeOnly = drives.filter {
            it.status.equals("APPROVED", ignoreCase = true) ||
                it.status.equals("ACTIVE", ignoreCase = true)
        }
        return FirebaseManager.CachedDrivesResult(activeOnly, cachedAt = cachedAt, isExpired = false)
    }

    companion object {
        private const val KEY_DRIVES_JSON = "KEY_DRIVES_JSON"
        private const val KEY_UNIVERSITY_ID = "KEY_UNIVERSITY_ID"
        private const val KEY_CACHED_AT = "KEY_CACHED_AT"
    }
}

class PlacementRepositoryImpl internal constructor(
    private val sessionManager: SessionManager,
    private val apiService: ApiService,
    private val driveCache: PlacementDriveCache,
    private val ioDispatcher: CoroutineDispatcher = Dispatchers.IO
) : PlacementRepository {

    constructor(context: Context) : this(
        sessionManager = SessionManager(context.applicationContext),
        apiService = ApiClient.getService(context.applicationContext),
        driveCache = HybridPlacementDriveCache(context.applicationContext)
    )

    // -------------------------------------------------------------------------
    // PLACEMENT DRIVES
    // -------------------------------------------------------------------------

    override suspend fun getPlacementDrives(query: String?): Resource<List<PlacementDriveModel>> =
        withContext(ioDispatcher) {
            val accessToken = sessionManager.getAccessToken()
            if (accessToken.isNullOrBlank()) {
                Log.w(TAG, "getPlacementDrives: missing access token")
                return@withContext Resource.Error("Session expired or missing. Please log in again.")
            }

            val universityId = sessionManager.getStudentProfile()?.universityId?.takeIf { it.isNotBlank() }

            // 1. FastAPI Backend is the single source of truth
            try {
                Log.d(TAG, "getPlacementDrives: calling FastAPI backend")
                val response = apiService.getPlacementDrives()
                when {
                    response.isSuccessful && response.body() != null -> {
                        val liveDrives = response.body()!!
                        Log.i(TAG, "getPlacementDrives: API returned ${liveDrives.size} live drives")

                        // Sync live snapshot to Firestore cache (purging stale drives even when list is empty)
                        try {
                            driveCache.syncDrives(liveDrives, universityId)
                        } catch (e: Exception) {
                            Log.w(TAG, "Firestore cache sync failed (non-fatal): ${e.message}")
                        }

                        val filtered = filterDrivesByQuery(liveDrives, query)
                        return@withContext Resource.Success(
                            data = filtered,
                            message = null,
                            isFromCache = false
                        )
                    }
                    response.code() == 401 -> {
                        Log.w(TAG, "getPlacementDrives: 401 Unauthorized - JWT expired or invalid")
                        return@withContext Resource.Error("Your session has expired. Please log in again.")
                    }
                    response.code() == 403 -> {
                        Log.w(TAG, "getPlacementDrives: 403 Forbidden")
                        return@withContext Resource.Error("Access denied. You do not have permission to view placement drives.")
                    }
                    response.code() == 404 -> {
                        Log.w(TAG, "getPlacementDrives: 404 Not Found")
                        return@withContext Resource.Error("Placement drives service endpoint not found (404).")
                    }
                    response.code() >= 500 -> {
                        Log.e(TAG, "getPlacementDrives: server error HTTP ${response.code()}")
                        return@withContext loadCachedDrivesFallback(
                            universityId = universityId,
                            query = query,
                            cacheNotice = "Server unavailable (HTTP ${response.code()}). Showing cached placement drives.",
                            emptyCacheError = "Server error (HTTP ${response.code()}). Please try again.",
                            expiredCacheError = "Server error (HTTP ${response.code()}) and cached drives expired. Please try again."
                        )
                    }
                    else -> {
                        Log.w(TAG, "getPlacementDrives: unexpected HTTP ${response.code()}")
                        return@withContext Resource.Error("Failed to load placement drives (HTTP ${response.code()}).")
                    }
                }
            } catch (e: JsonSyntaxException) {
                Log.e(TAG, "getPlacementDrives: malformed JSON - ${e.message}", e)
                return@withContext Resource.Error("Received malformed placement-drive data from server.")
            } catch (e: JsonParseException) {
                Log.e(TAG, "getPlacementDrives: JSON parse error - ${e.message}", e)
                return@withContext Resource.Error("Received invalid placement-drive data from server.")
            } catch (e: MalformedJsonException) {
                Log.e(TAG, "getPlacementDrives: malformed JSON stream - ${e.message}", e)
                return@withContext Resource.Error("Received malformed placement-drive data from server.")
            } catch (e: IllegalStateException) {
                Log.e(TAG, "getPlacementDrives: unexpected JSON structure - ${e.message}", e)
                return@withContext Resource.Error("Received invalid placement-drive data from server.")
            } catch (e: IOException) {
                Log.e(TAG, "getPlacementDrives: network unavailable - ${e.javaClass.simpleName}: ${e.message}", e)
                return@withContext loadCachedDrivesFallback(
                    universityId = universityId,
                    query = query,
                    cacheNotice = "Offline mode: showing cached placement drives.",
                    emptyCacheError = "Network unavailable. Check your connection and tap Retry.",
                    expiredCacheError = "Network unavailable and cached placement drives expired. Connect and tap Retry."
                )
            } catch (e: Exception) {
                Log.e(TAG, "getPlacementDrives: unexpected error - ${e.javaClass.simpleName}: ${e.message}", e)
                return@withContext Resource.Error("Unable to load placement drives: ${e.message ?: "Unknown error"}")
            }
        }

    private suspend fun loadCachedDrivesFallback(
        universityId: String?,
        query: String?,
        cacheNotice: String,
        emptyCacheError: String,
        expiredCacheError: String
    ): Resource<List<PlacementDriveModel>> {
        return try {
            Log.d(TAG, "getPlacementDrives: attempting Firestore cache fallback")
            val cached = driveCache.getCachedDrives(universityId)
            when {
                cached.isExpired -> {
                    Log.w(TAG, "getPlacementDrives: Firestore cache expired (cachedAt=${cached.cachedAt})")
                    Resource.Error(expiredCacheError)
                }
                cached.drives.isNotEmpty() -> {
                    Log.i(TAG, "getPlacementDrives: serving ${cached.drives.size} cached drives")
                    Resource.Success(
                        data = filterDrivesByQuery(cached.drives, query),
                        message = cacheNotice,
                        isFromCache = true
                    )
                }
                else -> {
                    Log.w(TAG, "getPlacementDrives: Firestore cache empty")
                    Resource.Error(emptyCacheError)
                }
            }
        } catch (e: Exception) {
            Log.e(TAG, "getPlacementDrives: Firestore cache failed - ${e.message}", e)
            Resource.Error(emptyCacheError)
        }
    }

    private fun filterDrivesByQuery(
        drives: List<PlacementDriveModel>,
        query: String?
    ): List<PlacementDriveModel> {
        if (query.isNullOrBlank()) return drives
        return drives.filter { drive ->
            drive.jobTitle.contains(query, ignoreCase = true) ||
                drive.jobDescription.contains(query, ignoreCase = true) ||
                drive.resolveCompanyName().contains(query, ignoreCase = true) ||
                (drive.eligibilityCriteria?.requiredSkills?.any {
                    it.contains(query, ignoreCase = true)
                } == true)
        }
    }

    override suspend fun getPlacementDriveById(driveId: String): Resource<PlacementDriveModel> =
        withContext(Dispatchers.IO) {
            if (sessionManager.getAccessToken().isNullOrBlank()) {
                return@withContext Resource.Error("Session expired or missing. Please log in again.")
            }

            try {
                Log.d(TAG, "getPlacementDriveById: $driveId")
                val response = apiService.getPlacementDriveById(driveId)
                when {
                    response.isSuccessful && response.body() != null ->
                        return@withContext Resource.Success(response.body()!!, isFromCache = false)
                    response.code() == 401 ->
                        return@withContext Resource.Error("Your session has expired. Please log in again.")
                    response.code() == 403 ->
                        return@withContext Resource.Error("Access denied to this placement drive.")
                    response.code() == 404 ->
                        return@withContext Resource.Error("Placement drive not found.")
                    else ->
                        Log.w(TAG, "getPlacementDriveById: HTTP ${response.code()}")
                }
            } catch (e: JsonParseException) {
                Log.e(TAG, "getPlacementDriveById: malformed JSON - ${e.message}", e)
                return@withContext Resource.Error("Received invalid drive details from server.")
            } catch (e: IOException) {
                Log.e(TAG, "getPlacementDriveById: network error - ${e.message}", e)
            } catch (e: Exception) {
                Log.e(TAG, "getPlacementDriveById: ${e.message}", e)
            }

            // Try non-expired Firestore cache only on network/5xx
            try {
                val universityId = sessionManager.getStudentProfile()?.universityId?.takeIf { it.isNotBlank() }
                val cachedResult = driveCache.getCachedDrives(universityId)
                if (!cachedResult.isExpired) {
                    val match = cachedResult.drives.find { it.id == driveId }
                    if (match != null) {
                        return@withContext Resource.Success(
                            data = match,
                            message = "Offline mode: showing cached drive details.",
                            isFromCache = true
                        )
                    }
                }
            } catch (e: Exception) {
                Log.e(TAG, "getPlacementDriveById Firestore: ${e.message}")
            }

            Resource.Error("Placement opportunity not found or network unavailable.")
        }

    // -------------------------------------------------------------------------
    // ELIGIBILITY
    // -------------------------------------------------------------------------

    override suspend fun checkEligibility(driveId: String): Resource<EligibilityCheckResult> =
        withContext(Dispatchers.IO) {
            try {
                val response = apiService.checkEligibility(driveId)
                if (response.isSuccessful && response.body() != null) {
                    return@withContext Resource.Success(response.body()!!)
                }
                Log.w(TAG, "checkEligibility: HTTP ${response.code()}")
            } catch (e: Exception) {
                Log.e(TAG, "checkEligibility: ${e.message}", e)
            }

            // Local fallback using cached student profile
            val profile = sessionManager.getStudentProfile()
            val cached = try {
                val universityId = profile?.universityId?.takeIf { it.isNotBlank() }
                driveCache.getCachedDrives(universityId).drives.find { it.id == driveId }
            } catch (_: Exception) { null }
            val criteria = cached?.eligibilityCriteria

            if (profile != null && criteria != null) {
                val reasons = mutableListOf<String>()
                if (profile.currentCgpa < criteria.minCgpa) {
                    reasons.add("Current CGPA (${profile.currentCgpa}) is below required minimum of ${criteria.minCgpa}")
                }
                if (profile.activeBacklogs > criteria.maxBacklogs) {
                    reasons.add("Active backlogs (${profile.activeBacklogs}) exceed maximum limit of ${criteria.maxBacklogs}")
                }
                Resource.Success(EligibilityCheckResult(reasons.isEmpty(), reasons))
            } else {
                Resource.Success(EligibilityCheckResult(true, emptyList()))
            }
        }

    // -------------------------------------------------------------------------
    // APPLICATIONS
    // -------------------------------------------------------------------------

    override suspend fun applyForDrive(driveId: String): Resource<ApplicationModel> =
        withContext(Dispatchers.IO) {
            try {
                Log.d(TAG, "applyForDrive: driveId=$driveId")
                val response = apiService.submitApplication(ApplicationSubmissionRequest(driveId))
                when {
                    response.isSuccessful && response.body() != null -> {
                        val app = response.body()!!
                        try {
                            val profile = sessionManager.getStudentProfile()
                            val uid = sessionManager.getUser()?.uid
                            FirebaseManager.saveApplicationToFirestore(
                                app = app,
                                studentName = profile?.fullName ?: sessionManager.getUser()?.name,
                                studentRegNo = profile?.registrationNumber ?: sessionManager.getUser()?.studentId,
                                universityId = profile?.universityId,
                                firebaseUid = uid
                            )
                        } catch (e: Exception) {
                            Log.w(TAG, "Firestore application sync failed: ${e.message}")
                        }
                        return@withContext Resource.Success(app)
                    }
                    response.code() == 400 ->
                        return@withContext Resource.Error("You have already applied for this placement drive.")
                    response.code() == 403 ->
                        return@withContext Resource.Error("Application rejected: You do not meet the minimum eligibility requirements.")
                    response.code() == 401 ->
                        return@withContext Resource.Error("Session expired. Please log in again.")
                    else -> {
                        Log.w(TAG, "applyForDrive: HTTP ${response.code()} - ${response.message()}")
                        return@withContext Resource.Error("Application failed (HTTP ${response.code()}). Please try again.")
                    }
                }
            } catch (e: Exception) {
                Log.e(TAG, "applyForDrive: ${e.message}", e)
                return@withContext Resource.Error("Network error while submitting application. Please check your connection.")
            }
        }

    override suspend fun getMyApplications(): Resource<List<ApplicationModel>> =
        withContext(Dispatchers.IO) {
            val uid = sessionManager.getUser()?.uid ?: ""

            try {
                val response = apiService.getMyApplications()
                if (response.isSuccessful && response.body() != null) {
                    return@withContext Resource.Success(response.body()!!)
                }
                Log.w(TAG, "getMyApplications: HTTP ${response.code()}")
            } catch (e: Exception) {
                Log.e(TAG, "getMyApplications: ${e.message}", e)
            }

            // Firestore fallback (scoped by Firebase Auth uid == User.id)
            if (uid.isNotBlank()) {
                try {
                    val firestoreApps = FirebaseManager.getApplicationsFromFirestore(uid)
                    if (firestoreApps.isNotEmpty()) {
                        return@withContext Resource.Success(firestoreApps, isFromCache = true)
                    }
                } catch (e: Exception) {
                    Log.e(TAG, "getMyApplications Firestore: ${e.message}", e)
                }
            }

            Resource.Success(emptyList())
        }

    override suspend fun withdrawApplication(
        applicationId: String,
        reason: String?
    ): Resource<ApplicationModel> = withContext(Dispatchers.IO) {
        try {
            val response = apiService.withdrawApplication(applicationId, reason)
            if (response.isSuccessful && response.body() != null) {
                return@withContext Resource.Success(response.body()!!)
            }
            Log.w(TAG, "withdrawApplication: HTTP ${response.code()}")
        } catch (e: Exception) {
            Log.e(TAG, "withdrawApplication: ${e.message}", e)
        }

        Resource.Error("Could not withdraw application. Please try again.")
    }

    // -------------------------------------------------------------------------
    // STUDENT PROFILE
    // -------------------------------------------------------------------------

    override suspend fun getStudentProfile(): Resource<StudentProfile> =
        withContext(Dispatchers.IO) {
            val uid = sessionManager.getUser()?.uid ?: ""

            try {
                val response = apiService.getStudentProfile()
                if (response.isSuccessful && response.body() != null) {
                    sessionManager.saveStudentProfile(response.body()!!)
                    return@withContext Resource.Success(response.body()!!)
                }
                Log.w(TAG, "getStudentProfile: HTTP ${response.code()}")
            } catch (e: Exception) {
                Log.e(TAG, "getStudentProfile: ${e.message}", e)
            }

            if (uid.isNotBlank()) {
                try {
                    val fbProfile = FirebaseManager.getStudentProfile(uid)
                    if (fbProfile != null) {
                        sessionManager.saveStudentProfile(fbProfile)
                        return@withContext Resource.Success(fbProfile, isFromCache = true)
                    }
                } catch (e: Exception) {
                    Log.e(TAG, "getStudentProfile Firestore: ${e.message}")
                }
            }

            val localProfile = sessionManager.getStudentProfile()
            if (localProfile != null) {
                Resource.Success(localProfile, isFromCache = true)
            } else {
                Resource.Error("Could not load student profile. Please check your connection.")
            }
        }

    override suspend fun updateStudentProfile(
        phone: String?,
        resumeUrl: String?,
        skills: List<String>?
    ): Resource<StudentProfile> = withContext(Dispatchers.IO) {
        val uid = sessionManager.getUser()?.uid ?: ""

        try {
            val response = apiService.updateStudentProfile(StudentProfileUpdateRequest(phone, resumeUrl, skills))
            if (response.isSuccessful && response.body() != null) {
                sessionManager.saveStudentProfile(response.body()!!)
                if (uid.isNotBlank()) {
                    try {
                        FirebaseManager.updateStudentProfileInFirestore(uid, phone, resumeUrl, skills)
                    } catch (e: Exception) {
                        Log.w(TAG, "updateStudentProfile Firestore sync: ${e.message}")
                    }
                }
                return@withContext Resource.Success(response.body()!!)
            }
            Log.w(TAG, "updateStudentProfile: HTTP ${response.code()}")
        } catch (e: Exception) {
            Log.e(TAG, "updateStudentProfile: ${e.message}", e)
        }

        if (uid.isNotBlank()) {
            try {
                FirebaseManager.updateStudentProfileInFirestore(uid, phone, resumeUrl, skills)
            } catch (e: Exception) {
                Log.w(TAG, "updateStudentProfile Firestore offline update: ${e.message}")
            }
        }

        val current = sessionManager.getStudentProfile()
        if (current != null) {
            val updated = current.copy(
                phoneNumber = phone ?: current.phoneNumber,
                resumeUrl = resumeUrl ?: current.resumeUrl,
                skills = skills ?: current.skills
            )
            sessionManager.saveStudentProfile(updated)
            Resource.Success(updated, isFromCache = true)
        } else {
            Resource.Error("Could not update profile. Please check your connection.")
        }
    }

    override suspend fun uploadResume(fileUri: Uri, fileName: String): Resource<String> = withContext(Dispatchers.IO) {
        val profile = sessionManager.getStudentProfile()
        val uid = sessionManager.getUser()?.uid ?: ""
        if (uid.isBlank()) {
            return@withContext Resource.Error("User session not found. Please log in again.")
        }
        try {
            val downloadUrl = FirebaseManager.uploadResume(
                studentId = uid,
                fileUri = fileUri,
                fileName = fileName,
                universityId = profile?.universityId
            )
            try {
                apiService.updateStudentProfile(StudentProfileUpdateRequest(resumeUrl = downloadUrl))
            } catch (e: Exception) {
                Log.w(TAG, "Resume URL sync to backend failed: ${e.message}")
            }
            Resource.Success(downloadUrl)
        } catch (e: Exception) {
            Log.e(TAG, "uploadResume: ${e.message}", e)
            Resource.Error(e.message ?: "Failed to upload resume to Firebase Storage.")
        }
    }

    // -------------------------------------------------------------------------
    // ANNOUNCEMENTS
    // -------------------------------------------------------------------------

    override suspend fun getAnnouncements(): Resource<List<AnnouncementModel>> =
        withContext(Dispatchers.IO) {
            try {
                val response = apiService.getAnnouncements()
                if (response.isSuccessful && response.body() != null) {
                    return@withContext Resource.Success(response.body()!!)
                }
                Log.w(TAG, "getAnnouncements: HTTP ${response.code()}")
            } catch (e: Exception) {
                Log.e(TAG, "getAnnouncements: ${e.message}", e)
            }
            Resource.Success(emptyList())
        }

    // -------------------------------------------------------------------------
    // INTERVIEW ROUNDS & SLOTS
    // -------------------------------------------------------------------------

    override suspend fun getRoundsForDrive(driveId: String): Resource<List<RecruitmentRoundModel>> =
        withContext(Dispatchers.IO) {
            try {
                val response = apiService.getRoundsForDrive(driveId)
                if (response.isSuccessful && response.body() != null) {
                    return@withContext Resource.Success(response.body()!!)
                }
                Log.w(TAG, "getRoundsForDrive: HTTP ${response.code()}")
            } catch (e: Exception) {
                Log.e(TAG, "getRoundsForDrive: ${e.message}", e)
            }
            Resource.Success(emptyList())
        }

    override suspend fun getSlotsForRound(roundId: String): Resource<List<InterviewSlotModel>> =
        withContext(Dispatchers.IO) {
            try {
                val response = apiService.getSlotsForRound(roundId)
                if (response.isSuccessful && response.body() != null) {
                    return@withContext Resource.Success(response.body()!!)
                }
                Log.w(TAG, "getSlotsForRound: HTTP ${response.code()}")
            } catch (e: Exception) {
                Log.e(TAG, "getSlotsForRound: ${e.message}", e)
            }
            Resource.Success(emptyList())
        }

    override suspend fun bookSlot(
        slotId: String,
        applicationId: String,
        notes: String?
    ): Resource<InterviewBookingModel> = withContext(Dispatchers.IO) {
        try {
            val response = apiService.bookInterviewSlot(SlotBookingRequest(slotId, applicationId, notes))
            when {
                response.isSuccessful && response.body() != null ->
                    return@withContext Resource.Success(response.body()!!)
                response.code() == 409 ->
                    return@withContext Resource.Error("This interview slot is already fully booked. Please select another slot.")
                response.code() == 400 ->
                    return@withContext Resource.Error("You already have an interview slot booked for this recruitment round.")
                else -> Log.w(TAG, "bookSlot: HTTP ${response.code()}")
            }
        } catch (e: Exception) {
            Log.e(TAG, "bookSlot: ${e.message}", e)
        }
        Resource.Error("Could not book interview slot. Please try again.")
    }

    override suspend fun getMyBookings(): Resource<List<InterviewBookingModel>> =
        withContext(Dispatchers.IO) {
            try {
                val response = apiService.getMyInterviewBookings()
                if (response.isSuccessful && response.body() != null) {
                    return@withContext Resource.Success(response.body()!!)
                }
                Log.w(TAG, "getMyBookings: HTTP ${response.code()}")
            } catch (e: Exception) {
                Log.e(TAG, "getMyBookings: ${e.message}", e)
            }
            Resource.Success(emptyList())
        }

    override suspend fun cancelBooking(bookingId: String): Resource<InterviewBookingModel> =
        withContext(Dispatchers.IO) {
            try {
                val response = apiService.cancelInterviewBooking(bookingId)
                if (response.isSuccessful && response.body() != null) {
                    return@withContext Resource.Success(response.body()!!)
                }
                Log.w(TAG, "cancelBooking: HTTP ${response.code()}")
            } catch (e: Exception) {
                Log.e(TAG, "cancelBooking: ${e.message}", e)
            }
            Resource.Error("Could not cancel interview booking.")
        }
}
