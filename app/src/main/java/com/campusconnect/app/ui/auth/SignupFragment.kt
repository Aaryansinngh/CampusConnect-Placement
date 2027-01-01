package com.campusconnect.app.ui.auth

import android.os.Bundle
import android.text.Editable
import android.text.TextWatcher
import android.util.Patterns
import android.view.LayoutInflater
import android.view.View
import android.view.ViewGroup
import android.widget.ArrayAdapter
import androidx.fragment.app.Fragment
import androidx.fragment.app.viewModels
import androidx.navigation.fragment.findNavController
import com.campusconnect.app.R
import com.campusconnect.app.data.model.DepartmentModel
import com.campusconnect.app.data.model.StudentRegisterRequest
import com.campusconnect.app.data.model.UniversityModel
import com.campusconnect.app.databinding.FragmentSignupBinding
import com.campusconnect.app.utils.Resource
import com.campusconnect.app.viewmodel.AuthViewModel
import com.campusconnect.app.viewmodel.ViewModelFactory
import com.google.android.material.snackbar.Snackbar

class SignupFragment : Fragment() {
    private var _binding: FragmentSignupBinding? = null
    private val binding get() = _binding!!
    private val authViewModel: AuthViewModel by viewModels { ViewModelFactory(requireContext()) }

    private var universityList: List<UniversityModel> = emptyList()
    private var departmentList: List<DepartmentModel> = emptyList()
    private var selectedUniversity: UniversityModel? = null
    private var selectedDepartment: DepartmentModel? = null

    override fun onCreateView(inflater: LayoutInflater, container: ViewGroup?, savedInstanceState: Bundle?): View {
        _binding = FragmentSignupBinding.inflate(inflater, container, false)
        return binding.root
    }

    override fun onViewCreated(view: View, savedInstanceState: Bundle?) {
        super.onViewCreated(view, savedInstanceState)

        setupInputValidation()
        setupDropdowns()
        setupListeners()
        observeViewModel()

        authViewModel.loadUniversities()
    }

    private fun setupInputValidation() {
        val clearErrorWatcher = object : TextWatcher {
            override fun beforeTextChanged(s: CharSequence?, start: Int, count: Int, after: Int) {}
            override fun onTextChanged(s: CharSequence?, start: Int, before: Int, count: Int) {
                binding.tilName.error = null
                binding.tilStudentId.error = null
                binding.tilUniversity.error = null
                binding.tilDepartment.error = null
                binding.tilGraduationYear.error = null
                binding.tilCgpa.error = null
                binding.tilEmail.error = null
                binding.tilPassword.error = null
                binding.tilConfirmPassword.error = null
                binding.tvError.visibility = View.GONE
            }
            override fun afterTextChanged(s: Editable?) {}
        }

        binding.etName.addTextChangedListener(clearErrorWatcher)
        binding.etStudentId.addTextChangedListener(clearErrorWatcher)
        binding.etGraduationYear.addTextChangedListener(clearErrorWatcher)
        binding.etCgpa.addTextChangedListener(clearErrorWatcher)
        binding.etEmail.addTextChangedListener(clearErrorWatcher)
        binding.etPassword.addTextChangedListener(clearErrorWatcher)
        binding.etConfirmPassword.addTextChangedListener(clearErrorWatcher)
    }

    private fun setupDropdowns() {
        binding.actvUniversity.setOnClickListener {
            if (universityList.isEmpty()) {
                authViewModel.loadUniversities()
            } else {
                binding.actvUniversity.showDropDown()
            }
        }

        binding.actvUniversity.setOnItemClickListener { _, _, position, _ ->
            val univ = universityList.getOrNull(position) ?: return@setOnItemClickListener
            selectedUniversity = univ
            binding.tilUniversity.error = null

            // Reset department selection when university changes
            selectedDepartment = null
            departmentList = emptyList()
            binding.actvDepartment.setText("", false)
            binding.actvDepartment.setAdapter(null)
            authViewModel.loadDepartments(universityId = univ.id)
        }

        binding.actvDepartment.setOnClickListener {
            val univ = selectedUniversity
            if (univ == null) {
                binding.tilUniversity.error = "Select a university first"
                return@setOnClickListener
            }
            if (departmentList.isEmpty()) {
                authViewModel.loadDepartments(universityId = univ.id)
            } else {
                binding.actvDepartment.showDropDown()
            }
        }

        binding.actvDepartment.setOnItemClickListener { _, _, position, _ ->
            selectedDepartment = departmentList.getOrNull(position)
            binding.tilDepartment.error = null
        }
    }

    private fun setupListeners() {
        binding.btnSignup.setOnClickListener {
            val name = binding.etName.text.toString().trim()
            val studentId = binding.etStudentId.text.toString().trim()
            val gradYearStr = binding.etGraduationYear.text.toString().trim()
            val cgpaStr = binding.etCgpa.text.toString().trim()
            val phone = binding.etPhone.text.toString().trim()
            val email = binding.etEmail.text.toString().trim()
            val password = binding.etPassword.text.toString().trim()
            val confirmPassword = binding.etConfirmPassword.text.toString().trim()

            if (name.length < 2) {
                binding.tilName.error = "Full Name (min 2 characters) is required"
                binding.etName.requestFocus()
                return@setOnClickListener
            }

            if (studentId.length < 2) {
                binding.tilStudentId.error = "Valid Student Registration Number is required"
                binding.etStudentId.requestFocus()
                return@setOnClickListener
            }

            val university = selectedUniversity
            if (university == null) {
                binding.tilUniversity.error = "Please select your university"
                binding.actvUniversity.requestFocus()
                return@setOnClickListener
            }

            val department = selectedDepartment
            if (department == null) {
                binding.tilDepartment.error = "Please select your department"
                binding.actvDepartment.requestFocus()
                return@setOnClickListener
            }

            val graduationYear = gradYearStr.toIntOrNull()
            if (graduationYear == null || graduationYear < 2000 || graduationYear > 2100) {
                binding.tilGraduationYear.error = "Enter a valid graduation year (e.g. 2026)"
                binding.etGraduationYear.requestFocus()
                return@setOnClickListener
            }

            val cgpa = cgpaStr.toDoubleOrNull()
            if (cgpa == null || cgpa < 0.0 || cgpa > 10.0) {
                binding.tilCgpa.error = "Enter CGPA between 0.0 and 10.0"
                binding.etCgpa.requestFocus()
                return@setOnClickListener
            }

            if (email.isBlank() || !Patterns.EMAIL_ADDRESS.matcher(email).matches()) {
                binding.tilEmail.error = "Please enter a valid email address (e.g. name@apex.edu)"
                binding.etEmail.requestFocus()
                return@setOnClickListener
            }

            if (password.length < 6) {
                binding.tilPassword.error = "Password must be at least 6 characters"
                binding.etPassword.requestFocus()
                return@setOnClickListener
            }

            if (password != confirmPassword) {
                binding.tilConfirmPassword.error = "Passwords do not match"
                binding.etConfirmPassword.requestFocus()
                return@setOnClickListener
            }

            val registerRequest = StudentRegisterRequest(
                email = email,
                password = password,
                fullName = name,
                universityCode = university.code,
                departmentCode = department.code,
                registrationNumber = studentId,
                degree = "B.Tech",
                graduationYear = graduationYear,
                currentCgpa = cgpa,
                activeBacklogs = 0,
                skills = emptyList(),
                phoneNumber = phone.takeIf { it.isNotBlank() }
            )

            authViewModel.signup(registerRequest)
        }

        binding.tvLoginLink.setOnClickListener {
            findNavController().navigateUp()
        }
    }

    private fun observeViewModel() {
        authViewModel.universities.observe(viewLifecycleOwner) { result ->
            when (result) {
                is Resource.Loading -> {
                    binding.tilUniversity.helperText = "Loading universities..."
                }
                is Resource.Success -> {
                    binding.tilUniversity.helperText = null
                    universityList = result.data ?: emptyList()
                    val labels = universityList.map { "${it.code} - ${it.name}" }
                    val adapter = ArrayAdapter(requireContext(), android.R.layout.simple_dropdown_item_1line, labels)
                    binding.actvUniversity.setAdapter(adapter)

                    if (universityList.size == 1 && selectedUniversity == null) {
                        val onlyUniv = universityList.first()
                        selectedUniversity = onlyUniv
                        binding.actvUniversity.setText(labels.first(), false)
                        authViewModel.loadDepartments(universityId = onlyUniv.id)
                    }
                }
                is Resource.Error -> {
                    binding.tilUniversity.helperText = null
                    val msg = result.message ?: "Unable to load universities."
                    binding.tilUniversity.error = msg
                    Snackbar.make(binding.root, msg, Snackbar.LENGTH_LONG)
                        .setAction("Retry") { authViewModel.loadUniversities() }
                        .show()
                }
            }
        }

        authViewModel.departments.observe(viewLifecycleOwner) { result ->
            when (result) {
                is Resource.Loading -> {
                    binding.tilDepartment.helperText = "Loading departments..."
                }
                is Resource.Success -> {
                    binding.tilDepartment.helperText = null
                    departmentList = result.data ?: emptyList()
                    val labels = departmentList.map { "${it.code} - ${it.name}" }
                    val adapter = ArrayAdapter(requireContext(), android.R.layout.simple_dropdown_item_1line, labels)
                    binding.actvDepartment.setAdapter(adapter)
                }
                is Resource.Error -> {
                    binding.tilDepartment.helperText = null
                    val msg = result.message ?: "Unable to load departments."
                    binding.tilDepartment.error = msg
                    Snackbar.make(binding.root, msg, Snackbar.LENGTH_LONG)
                        .setAction("Retry") {
                            selectedUniversity?.let { authViewModel.loadDepartments(universityId = it.id) }
                        }
                        .show()
                }
            }
        }

        authViewModel.signupState.observe(viewLifecycleOwner) { result ->
            when (result) {
                is Resource.Loading -> {
                    binding.tvError.visibility = View.GONE
                    binding.btnSignup.isEnabled = false
                    binding.btnSignup.text = "Creating Account..."
                }
                is Resource.Success -> {
                    binding.btnSignup.isEnabled = true
                    binding.btnSignup.text = getString(R.string.create_account)
                    val email = result.data?.email ?: binding.etEmail.text.toString().trim()
                    Snackbar.make(
                        binding.root,
                        "Account created! Check $email to verify your email before signing in.",
                        Snackbar.LENGTH_LONG
                    ).show()
                    findNavController().navigateUp()
                }
                is Resource.Error -> {
                    binding.btnSignup.isEnabled = true
                    binding.btnSignup.text = getString(R.string.create_account)
                    val msg = result.message ?: "Registration failed. Please try again."
                    binding.tvError.text = msg
                    binding.tvError.visibility = View.VISIBLE
                    Snackbar.make(binding.root, msg, Snackbar.LENGTH_LONG).show()
                }
            }
        }
    }

    override fun onDestroyView() {
        super.onDestroyView()
        _binding = null
    }
}
