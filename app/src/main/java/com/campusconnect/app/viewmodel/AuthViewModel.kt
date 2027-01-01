package com.campusconnect.app.viewmodel

import androidx.lifecycle.LiveData
import androidx.lifecycle.MutableLiveData
import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewModelScope
import com.campusconnect.app.data.model.DepartmentModel
import com.campusconnect.app.data.model.StudentRegisterRequest
import com.campusconnect.app.data.model.UniversityModel
import com.campusconnect.app.data.model.User
import com.campusconnect.app.data.repository.AuthRepository
import com.campusconnect.app.utils.Resource
import kotlinx.coroutines.launch

class AuthViewModel(private val authRepository: AuthRepository) : ViewModel() {
    private val _authState = MutableLiveData<Resource<User>>()
    val authState: LiveData<Resource<User>> = _authState

    private val _currentUser = MutableLiveData<User?>()
    val currentUser: LiveData<User?> = _currentUser

    private val _sessionChecked = MutableLiveData(false)
    val sessionChecked: LiveData<Boolean> = _sessionChecked

    private val _universities = MutableLiveData<Resource<List<UniversityModel>>>()
    val universities: LiveData<Resource<List<UniversityModel>>> = _universities

    private val _departments = MutableLiveData<Resource<List<DepartmentModel>>>()
    val departments: LiveData<Resource<List<DepartmentModel>>> = _departments

    private val _forgotPasswordState = MutableLiveData<Resource<String>>()
    val forgotPasswordState: LiveData<Resource<String>> = _forgotPasswordState

    private val _resetPasswordState = MutableLiveData<Resource<String>>()
    val resetPasswordState: LiveData<Resource<String>> = _resetPasswordState

    private val _signupState = MutableLiveData<Resource<User>>()
    val signupState: LiveData<Resource<User>> = _signupState

    private val _resendVerificationState = MutableLiveData<Resource<String>>()
    val resendVerificationState: LiveData<Resource<String>> = _resendVerificationState

    private var isCheckingSession = false

    init {
        checkCurrentUser()
    }

    fun checkCurrentUser() {
        if (isCheckingSession) return
        isCheckingSession = true
        viewModelScope.launch {
            _sessionChecked.value = false
            try {
                _currentUser.value = authRepository.getCurrentUser()
            } finally {
                isCheckingSession = false
                _sessionChecked.value = true
            }
        }
    }

    fun login(email: String, pass: String) {
        _authState.value = Resource.Loading()
        viewModelScope.launch {
            val result = authRepository.login(email, pass)
            _authState.value = result
            if (result is Resource.Success) {
                _currentUser.value = result.data
            }
        }
    }

    fun signup(request: StudentRegisterRequest) {
        _signupState.value = Resource.Loading()
        viewModelScope.launch {
            _signupState.value = authRepository.signup(request)
        }
    }

    fun loadUniversities() {
        _universities.value = Resource.Loading()
        viewModelScope.launch {
            _universities.value = authRepository.getUniversities()
        }
    }

    fun loadDepartments(universityId: String? = null, universityCode: String? = null) {
        _departments.value = Resource.Loading()
        viewModelScope.launch {
            _departments.value = authRepository.getDepartments(universityId, universityCode)
        }
    }

    fun logout(onComplete: (() -> Unit)? = null) {
        viewModelScope.launch {
            authRepository.logout()
            _currentUser.value = null
            onComplete?.invoke()
        }
    }

    fun forgotPassword(email: String) {
        _forgotPasswordState.value = Resource.Loading()
        viewModelScope.launch {
            _forgotPasswordState.value = authRepository.forgotPassword(email)
        }
    }

    fun resetPassword(token: String, newPassword: String) {
        _resetPasswordState.value = Resource.Loading()
        viewModelScope.launch {
            _resetPasswordState.value = authRepository.resetPassword(token, newPassword)
        }
    }

    fun resendVerification(email: String) {
        _resendVerificationState.value = Resource.Loading()
        viewModelScope.launch {
            _resendVerificationState.value = authRepository.resendVerification(email)
        }
    }

    fun switchDemoRole(role: String) {
        _authState.value = Resource.Loading()
        viewModelScope.launch {
            val result = authRepository.switchDemoRole(role)
            _authState.value = result
            if (result is Resource.Success) {
                _currentUser.value = result.data
            }
        }
    }
}
