package com.campusconnect.app.utils

sealed class Resource<T>(
    val data: T? = null,
    val message: String? = null,
    val isFromCache: Boolean = false
) {
    class Success<T>(
        data: T,
        message: String? = null,
        isFromCache: Boolean = false
    ) : Resource<T>(data = data, message = message, isFromCache = isFromCache)

    class Error<T>(message: String, data: T? = null) : Resource<T>(data = data, message = message)
    class Loading<T>(data: T? = null) : Resource<T>(data = data)
}
