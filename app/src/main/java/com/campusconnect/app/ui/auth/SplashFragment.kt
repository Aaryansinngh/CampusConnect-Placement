package com.campusconnect.app.ui.auth

import android.os.Bundle
import android.view.LayoutInflater
import android.view.View
import android.view.ViewGroup
import androidx.fragment.app.Fragment
import androidx.fragment.app.viewModels
import androidx.navigation.NavOptions
import androidx.navigation.fragment.findNavController
import com.campusconnect.app.R
import com.campusconnect.app.data.model.User
import com.campusconnect.app.databinding.FragmentSplashBinding
import com.campusconnect.app.viewmodel.AuthViewModel
import com.campusconnect.app.viewmodel.ViewModelFactory

class SplashFragment : Fragment() {

    private var _binding: FragmentSplashBinding? = null
    private val binding get() = _binding!!

    private val authViewModel: AuthViewModel by viewModels {
        ViewModelFactory(requireContext())
    }

    private var hasNavigated = false

    override fun onCreateView(
        inflater: LayoutInflater,
        container: ViewGroup?,
        savedInstanceState: Bundle?
    ): View {
        _binding = FragmentSplashBinding.inflate(inflater, container, false)
        return binding.root
    }

    override fun onViewCreated(view: View, savedInstanceState: Bundle?) {
        super.onViewCreated(view, savedInstanceState)

        authViewModel.sessionChecked.observe(viewLifecycleOwner) { checked ->
            if (checked == true && !hasNavigated && isAdded) {
                val navController = findNavController()

                if (navController.currentDestination?.id == R.id.splashFragment) {
                    hasNavigated = true

                    val user = authViewModel.currentUser.value
                    if (user == null) {
                        navController.navigate(R.id.action_splash_to_login)
                    } else {
                        val popSplashOptions = NavOptions.Builder()
                            .setPopUpTo(R.id.splashFragment, true)
                            .build()
                        when (user.role) {
                            User.ROLE_SUPER_ADMIN ->
                                navController.navigate(R.id.superAdminDashboardFragment, null, popSplashOptions)
                            User.ROLE_TPO_ADMIN, User.ROLE_CLUB_ADMIN ->
                                navController.navigate(R.id.adminDashboardFragment, null, popSplashOptions)
                            User.ROLE_RECRUITER ->
                                navController.navigate(R.id.placementDrivesFragment, null, popSplashOptions)
                            else ->
                                navController.navigate(R.id.action_splash_to_home)
                        }
                    }
                }
            }
        }

        authViewModel.checkCurrentUser()
    }

    override fun onDestroyView() {
        super.onDestroyView()
        _binding = null
    }
}
