package com.campusconnect.app.ui.placements

import android.os.Bundle
import android.text.Editable
import android.text.TextWatcher
import android.view.LayoutInflater
import android.view.View
import android.view.ViewGroup
import androidx.fragment.app.Fragment
import androidx.fragment.app.viewModels
import androidx.navigation.fragment.findNavController
import com.campusconnect.app.R
import com.campusconnect.app.adapter.PlacementDriveAdapter
import com.campusconnect.app.databinding.FragmentPlacementDrivesBinding
import com.campusconnect.app.utils.Resource
import com.campusconnect.app.viewmodel.PlacementViewModel
import com.campusconnect.app.viewmodel.ViewModelFactory
import com.google.android.material.snackbar.Snackbar

class PlacementDrivesFragment : Fragment() {

    private var _binding: FragmentPlacementDrivesBinding? = null
    private val binding get() = _binding!!

    private val viewModel: PlacementViewModel by viewModels {
        ViewModelFactory(requireContext())
    }

    private lateinit var driveAdapter: PlacementDriveAdapter
    private var searchWatcher: TextWatcher? = null
    private var pausedAtMs: Long = 0L

    override fun onCreateView(
        inflater: LayoutInflater,
        container: ViewGroup?,
        savedInstanceState: Bundle?
    ): View {
        _binding = FragmentPlacementDrivesBinding.inflate(inflater, container, false)
        return binding.root
    }

    override fun onViewCreated(view: View, savedInstanceState: Bundle?) {
        super.onViewCreated(view, savedInstanceState)

        setupRecyclerView()
        setupListeners()
        observeViewModel()

        val currentQuery = binding.etSearchDrives.text?.toString()?.trim()?.takeIf { it.isNotBlank() }
        viewModel.loadPlacementDrives(query = currentQuery)
    }

    override fun onPause() {
        super.onPause()
        pausedAtMs = System.currentTimeMillis()
    }

    override fun onResume() {
        super.onResume()
        // Only check for stale data when returning from another screen or background
        if (pausedAtMs > 0L) {
            pausedAtMs = 0L
            viewModel.refreshIfStale(minIntervalMs = 3_000L)
        }
    }

    private fun setupRecyclerView() {
        driveAdapter = PlacementDriveAdapter { drive ->
            val bundle = Bundle().apply {
                putString("driveId", drive.id)
            }
            findNavController().navigate(R.id.placementDriveDetailFragment, bundle)
        }
        binding.rvPlacementDrives.adapter = driveAdapter
    }

    private fun setupListeners() {
        binding.swipeRefresh.setOnRefreshListener {
            viewModel.refreshPlacementDrives()
        }

        binding.btnRetry.setOnClickListener {
            viewModel.refreshPlacementDrives()
        }

        val watcher = object : TextWatcher {
            override fun beforeTextChanged(s: CharSequence?, start: Int, count: Int, after: Int) {}
            override fun onTextChanged(s: CharSequence?, start: Int, before: Int, count: Int) {
                val query = s?.toString()?.trim()
                viewModel.filterDrivesLocally(if (!query.isNullOrBlank()) query else null)
            }
            override fun afterTextChanged(s: Editable?) {}
        }
        searchWatcher = watcher
        binding.etSearchDrives.addTextChangedListener(watcher)
    }

    private fun observeViewModel() {
        viewModel.drives.observe(viewLifecycleOwner) { result ->
            when (result) {
                is Resource.Loading -> {
                    binding.layoutEmpty.visibility = View.GONE
                    binding.btnRetry.visibility = View.GONE
                    if (driveAdapter.itemCount == 0 && !binding.swipeRefresh.isRefreshing) {
                        binding.progressBar.visibility = View.VISIBLE
                        binding.rvPlacementDrives.visibility = View.GONE
                    }
                }
                is Resource.Success -> {
                    binding.swipeRefresh.isRefreshing = false
                    binding.progressBar.visibility = View.GONE
                    binding.btnRetry.visibility = View.GONE

                    if (result.isFromCache) {
                        binding.tvCacheBanner.text =
                            result.message ?: "Offline mode: showing cached placement drives."
                        binding.tvCacheBanner.visibility = View.VISIBLE
                    } else {
                        binding.tvCacheBanner.visibility = View.GONE
                    }

                    val drives = result.data ?: emptyList()
                    driveAdapter.submitList(drives)

                    if (drives.isEmpty()) {
                        binding.rvPlacementDrives.visibility = View.GONE
                        binding.layoutEmpty.visibility = View.VISIBLE
                        binding.tvEmptyTitle.text = "No Placement Drives Found"
                        val hasQuery = !binding.etSearchDrives.text.isNullOrBlank()
                        binding.tvEmptyMessage.text = if (hasQuery) {
                            "No placement drives match your search query."
                        } else {
                            "There are no active recruitment drives right now."
                        }
                    } else {
                        binding.layoutEmpty.visibility = View.GONE
                        binding.rvPlacementDrives.visibility = View.VISIBLE
                    }
                }
                is Resource.Error -> {
                    binding.swipeRefresh.isRefreshing = false
                    binding.progressBar.visibility = View.GONE
                    binding.tvCacheBanner.visibility = View.GONE

                    val errorMessage = result.message ?: "Failed to load placement drives."
                    if (driveAdapter.itemCount == 0) {
                        binding.rvPlacementDrives.visibility = View.GONE
                        binding.layoutEmpty.visibility = View.VISIBLE
                        binding.tvEmptyTitle.text = "Could Not Load Placement Drives"
                        binding.tvEmptyMessage.text = errorMessage
                        binding.btnRetry.visibility = View.VISIBLE
                    } else {
                        binding.layoutEmpty.visibility = View.GONE
                        Snackbar.make(binding.root, errorMessage, Snackbar.LENGTH_LONG)
                            .setAction("Retry") { viewModel.refreshPlacementDrives() }
                            .show()
                    }
                }
            }
        }
    }

    override fun onDestroyView() {
        searchWatcher?.let { binding.etSearchDrives.removeTextChangedListener(it) }
        searchWatcher = null
        super.onDestroyView()
        _binding = null
    }
}
