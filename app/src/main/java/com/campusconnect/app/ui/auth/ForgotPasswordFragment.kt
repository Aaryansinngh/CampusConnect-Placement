package com.campusconnect.app.ui.auth

import android.os.Bundle
import android.text.Editable
import android.text.TextWatcher
import android.view.LayoutInflater
import android.view.View
import android.view.ViewGroup
import androidx.fragment.app.Fragment
import androidx.fragment.app.viewModels
import androidx.navigation.fragment.findNavController
import com.campusconnect.app.databinding.FragmentForgotPasswordBinding
import com.campusconnect.app.utils.Resource
import com.campusconnect.app.viewmodel.AuthViewModel
import com.campusconnect.app.viewmodel.ViewModelFactory
import com.google.android.material.snackbar.Snackbar

class ForgotPasswordFragment : Fragment() {
    private var _binding: FragmentForgotPasswordBinding? = null
    private val binding get() = _binding!!
    private val authViewModel: AuthViewModel by viewModels { ViewModelFactory(requireContext()) }

    override fun onCreateView(
        inflater: LayoutInflater,
        container: ViewGroup?,
        savedInstanceState: Bundle?
    ): View {
        _binding = FragmentForgotPasswordBinding.inflate(inflater, container, false)
        return binding.root
    }

    override fun onViewCreated(view: View, savedInstanceState: Bundle?) {
        super.onViewCreated(view, savedInstanceState)

        arguments?.getString("email")?.takeIf { it.isNotBlank() }?.let {
            binding.etEmail.setText(it)
        }
        arguments?.getString("token")?.takeIf { it.isNotBlank() }?.let {
            binding.etToken.setText(it)
        }

        setupWatchers()
        setupListeners()
        observeViewModel()
    }

    private fun setupWatchers() {
        val clearWatcher = object : TextWatcher {
            override fun beforeTextChanged(s: CharSequence?, start: Int, count: Int, after: Int) {}
            override fun onTextChanged(s: CharSequence?, start: Int, before: Int, count: Int) {
                binding.tilEmail.error = null
                binding.tilToken.error = null
                binding.tilNewPassword.error = null
                binding.tilConfirmPassword.error = null
                binding.tvResetError.visibility = View.GONE
            }
            override fun afterTextChanged(s: Editable?) {}
        }
        binding.etEmail.addTextChangedListener(clearWatcher)
        binding.etToken.addTextChangedListener(clearWatcher)
        binding.etNewPassword.addTextChangedListener(clearWatcher)
        binding.etConfirmPassword.addTextChangedListener(clearWatcher)
    }

    private fun setupListeners() {
        binding.btnSendReset.setOnClickListener {
            val email = binding.etEmail.text.toString().trim()
            if (email.isBlank()) {
                binding.tilEmail.error = "Email address is required"
                binding.etEmail.requestFocus()
                return@setOnClickListener
            }
            authViewModel.forgotPassword(email)
        }

        binding.btnResetPassword.setOnClickListener {
            val token = binding.etToken.text.toString().trim()
            val newPassword = binding.etNewPassword.text.toString()
            val confirmPassword = binding.etConfirmPassword.text.toString()

            if (token.length < 16) {
                binding.tilToken.error = "Enter a valid reset token"
                binding.etToken.requestFocus()
                return@setOnClickListener
            }
            if (newPassword.length < 8) {
                binding.tilNewPassword.error = "Password must be at least 8 characters"
                binding.etNewPassword.requestFocus()
                return@setOnClickListener
            }
            if (newPassword != confirmPassword) {
                binding.tilConfirmPassword.error = "Passwords do not match"
                binding.etConfirmPassword.requestFocus()
                return@setOnClickListener
            }

            authViewModel.resetPassword(token, newPassword)
        }

        binding.btnBackToLogin.setOnClickListener {
            findNavController().navigateUp()
        }
    }

    private fun observeViewModel() {
        authViewModel.forgotPasswordState.observe(viewLifecycleOwner) { result ->
            when (result) {
                is Resource.Loading -> {
                    binding.btnSendReset.isEnabled = false
                    binding.btnSendReset.text = "Sending..."
                    binding.tvRequestStatus.visibility = View.GONE
                }
                is Resource.Success -> {
                    binding.btnSendReset.isEnabled = true
                    binding.btnSendReset.text = "Send Reset Link"
                    binding.tvRequestStatus.text = result.data
                    binding.tvRequestStatus.visibility = View.VISIBLE
                }
                is Resource.Error -> {
                    binding.btnSendReset.isEnabled = true
                    binding.btnSendReset.text = "Send Reset Link"
                    val msg = result.message ?: "Failed to request password reset"
                    binding.tvRequestStatus.text = msg
                    binding.tvRequestStatus.visibility = View.VISIBLE
                    Snackbar.make(binding.root, msg, Snackbar.LENGTH_LONG).show()
                }
            }
        }

        authViewModel.resetPasswordState.observe(viewLifecycleOwner) { result ->
            when (result) {
                is Resource.Loading -> {
                    binding.btnResetPassword.isEnabled = false
                    binding.btnResetPassword.text = "Updating..."
                    binding.tvResetError.visibility = View.GONE
                }
                is Resource.Success -> {
                    binding.btnResetPassword.isEnabled = true
                    binding.btnResetPassword.text = "Update Password"
                    Snackbar.make(
                        binding.root,
                        result.data ?: "Password updated. Please sign in.",
                        Snackbar.LENGTH_LONG
                    ).show()
                    findNavController().navigateUp()
                }
                is Resource.Error -> {
                    binding.btnResetPassword.isEnabled = true
                    binding.btnResetPassword.text = "Update Password"
                    val msg = result.message ?: "Unable to reset password"
                    binding.tvResetError.text = msg
                    binding.tvResetError.visibility = View.VISIBLE
                }
            }
        }
    }

    override fun onDestroyView() {
        super.onDestroyView()
        _binding = null
    }
}
