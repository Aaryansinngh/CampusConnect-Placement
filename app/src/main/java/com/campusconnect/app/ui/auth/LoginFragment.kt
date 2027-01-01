package com.campusconnect.app.ui.auth

import android.os.Bundle
import android.text.Editable
import android.text.TextWatcher
import android.view.LayoutInflater
import android.view.View
import android.view.ViewGroup
import android.widget.Toast
import androidx.fragment.app.Fragment
import androidx.fragment.app.viewModels
import androidx.navigation.NavOptions
import androidx.navigation.fragment.findNavController
import com.campusconnect.app.BuildConfig
import com.campusconnect.app.R
import com.campusconnect.app.data.model.User
import com.campusconnect.app.databinding.FragmentLoginBinding
import com.campusconnect.app.utils.Resource
import com.campusconnect.app.viewmodel.AuthViewModel
import com.campusconnect.app.viewmodel.ViewModelFactory
import com.google.android.material.snackbar.Snackbar

class LoginFragment : Fragment() {
    private var _binding: FragmentLoginBinding? = null
    private val binding get() = _binding!!
    private val authViewModel: AuthViewModel by viewModels { ViewModelFactory(requireContext()) }

    override fun onCreateView(inflater: LayoutInflater, container: ViewGroup?, savedInstanceState: Bundle?): View {
        _binding = FragmentLoginBinding.inflate(inflater, container, false)
        return binding.root
    }

    override fun onViewCreated(view: View, savedInstanceState: Bundle?) {
        super.onViewCreated(view, savedInstanceState)

        setupInputValidation()
        setupListeners()
        observeViewModel()
    }

    private fun setupInputValidation() {
        val clearWatcher = object : TextWatcher {
            override fun beforeTextChanged(s: CharSequence?, start: Int, count: Int, after: Int) {}
            override fun onTextChanged(s: CharSequence?, start: Int, before: Int, count: Int) {
                binding.tilEmail.error = null
                binding.tilPassword.error = null
                binding.tvError.visibility = View.GONE
            }
            override fun afterTextChanged(s: Editable?) {}
        }
        binding.etEmail.addTextChangedListener(clearWatcher)
        binding.etPassword.addTextChangedListener(clearWatcher)
    }

    private fun setupListeners() {
        binding.btnLogin.setOnClickListener {
            val email = binding.etEmail.text.toString().trim()
            val password = binding.etPassword.text.toString().trim()

            if (email.isBlank()) {
                binding.tilEmail.error = "Email address is required"
                binding.etEmail.requestFocus()
                return@setOnClickListener
            }

            if (password.isBlank()) {
                binding.tilPassword.error = "Password is required"
                binding.etPassword.requestFocus()
                return@setOnClickListener
            }

            binding.btnLogin.isEnabled = false
            binding.btnLogin.text = "Signing In..."
            authViewModel.login(email, password)
        }

        binding.tvSignup.setOnClickListener {
            findNavController().navigate(R.id.action_login_to_signup)
        }

        binding.tvForgotPassword.setOnClickListener {
            val email = binding.etEmail.text.toString().trim()
            val args = Bundle().apply {
                if (email.isNotBlank()) putString("email", email)
            }
            findNavController().navigate(R.id.action_login_to_forgotPassword, args)
        }

        if (!BuildConfig.DEBUG) {
            binding.btnDemoStudent.visibility = View.GONE
            binding.btnDemoAdmin.visibility = View.GONE
            binding.btnDemoSuper.visibility = View.GONE
        }

        binding.btnDemoStudent.setOnClickListener {
            setAuthButtonsEnabled(false)
            binding.btnLogin.text = "Signing In (Student)..."
            authViewModel.switchDemoRole(User.ROLE_STUDENT)
        }

        binding.btnDemoAdmin.setOnClickListener {
            setAuthButtonsEnabled(false)
            binding.btnLogin.text = "Signing In (TPO Admin)..."
            authViewModel.switchDemoRole(User.ROLE_TPO_ADMIN)
        }

        binding.btnDemoSuper.setOnClickListener {
            setAuthButtonsEnabled(false)
            binding.btnLogin.text = "Signing In (Super Admin)..."
            authViewModel.switchDemoRole(User.ROLE_SUPER_ADMIN)
        }
    }

    private fun setAuthButtonsEnabled(enabled: Boolean) {
        binding.btnLogin.isEnabled = enabled
        binding.btnDemoStudent.isEnabled = enabled
        binding.btnDemoAdmin.isEnabled = enabled
        binding.btnDemoSuper.isEnabled = enabled
    }

    private fun observeViewModel() {
        authViewModel.authState.observe(viewLifecycleOwner) { result ->
            when (result) {
                is Resource.Loading -> {
                    binding.tvError.visibility = View.GONE
                    setAuthButtonsEnabled(false)
                    if (binding.btnLogin.text == getString(R.string.login)) {
                        binding.btnLogin.text = "Signing In..."
                    }
                }
                is Resource.Success -> {
                    setAuthButtonsEnabled(true)
                    binding.btnLogin.text = getString(R.string.login)
                    navigateForRole(result.data?.role)
                }
                is Resource.Error -> {
                    setAuthButtonsEnabled(true)
                    binding.btnLogin.text = getString(R.string.login)
                    val msg = result.message ?: "Authentication failed. Please check credentials."
                    binding.tvError.text = msg
                    binding.tvError.visibility = View.VISIBLE
                    val snackbar = Snackbar.make(binding.root, msg, Snackbar.LENGTH_LONG)
                    val email = binding.etEmail.text.toString().trim()
                    if (msg.contains("not verified", ignoreCase = true) && email.isNotBlank()) {
                        snackbar.setAction("Resend") {
                            authViewModel.resendVerification(email)
                        }
                    }
                    snackbar.show()
                }
            }
        }

        authViewModel.resendVerificationState.observe(viewLifecycleOwner) { result ->
            when (result) {
                is Resource.Success -> {
                    Snackbar.make(
                        binding.root,
                        result.data ?: "Verification email sent.",
                        Snackbar.LENGTH_LONG
                    ).show()
                }
                is Resource.Error -> {
                    Snackbar.make(
                        binding.root,
                        result.message ?: "Could not resend verification email.",
                        Snackbar.LENGTH_LONG
                    ).show()
                }
                is Resource.Loading -> Unit
            }
        }
    }

    private fun navigateForRole(role: String?) {
        val navController = findNavController()
        if (navController.currentDestination?.id != R.id.loginFragment) return

        val popLoginOptions = NavOptions.Builder()
            .setPopUpTo(R.id.loginFragment, true)
            .build()

        when (role) {
            User.ROLE_SUPER_ADMIN ->
                navController.navigate(R.id.superAdminDashboardFragment, null, popLoginOptions)
            User.ROLE_TPO_ADMIN, User.ROLE_CLUB_ADMIN ->
                navController.navigate(R.id.adminDashboardFragment, null, popLoginOptions)
            User.ROLE_RECRUITER ->
                navController.navigate(R.id.placementDrivesFragment, null, popLoginOptions)
            else ->
                navController.navigate(R.id.action_login_to_home)
        }
    }

    override fun onDestroyView() {
        super.onDestroyView()
        _binding = null
    }
}
