package org.androidtimemachine.companion.net

import android.os.SystemClock
import java.util.concurrent.TimeUnit
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import kotlinx.serialization.json.Json
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.RequestBody
import okhttp3.ResponseBody
import org.androidtimemachine.companion.data.Preferences
import retrofit2.HttpException
import retrofit2.Response
import retrofit2.Retrofit
import retrofit2.converter.kotlinx.serialization.asConverterFactory
import retrofit2.http.Body
import retrofit2.http.DELETE
import retrofit2.http.GET
import retrofit2.http.Header
import retrofit2.http.POST
import retrofit2.http.PUT
import retrofit2.http.Path
import retrofit2.http.Query
import retrofit2.http.Streaming

interface CompanionApi {
    @POST("api/device/v1/enroll")
    suspend fun enroll(@Body body: EnrollRequest): Tokens

    @POST("api/device/v1/token")
    suspend fun refresh(@Body body: RefreshRequest): Tokens

    @PUT("api/device/v1/wireless-pairing")
    suspend fun offerPairing(@Header("Authorization") auth: String, @Body body: PairingOffer): Response<ResponseBody>

    @DELETE("api/device/v1/wireless-pairing")
    suspend fun withdrawPairing(@Header("Authorization") auth: String): Response<ResponseBody>

    @GET("api/device/v1/status")
    suspend fun status(@Header("Authorization") auth: String): DeviceStatus

    @POST("api/device/v1/heartbeat")
    suspend fun heartbeat(@Header("Authorization") auth: String, @Body body: HeartbeatRequest): HeartbeatResponse

    @Streaming
    @GET("api/v1/app/android-time-machine.apk")
    suspend fun appPackage(): ResponseBody

    @POST("api/device/v1/backups")
    suspend fun start(@Header("Authorization") auth: String, @Body body: StartRequest): StartResponse

    @POST("api/device/v1/backups/{id}/entries")
    suspend fun announce(@Header("Authorization") auth: String, @Path("id") id: String, @Body body: EntriesRequest): UploadPlan

    @PUT("api/device/v1/backups/{id}/content/{sha}")
    suspend fun upload(
        @Header("Authorization") auth: String,
        @Path("id") id: String,
        @Path("sha") sha: String,
        @Query("offset") offset: Long,
        @Header("X-Chunk-SHA256") checksum: String,
        @Body chunk: RequestBody,
    ): ChunkResult

    @POST("api/device/v1/backups/{id}/commit")
    suspend fun commit(@Header("Authorization") auth: String, @Path("id") id: String, @Body body: CommitRequest): Response<ResponseBody>

    @GET("api/device/v1/backups/{id}")
    suspend fun backup(@Header("Authorization") auth: String, @Path("id") id: String): BackupState

    @GET("api/device/v1/restores/{id}")
    suspend fun restorePlan(@Header("Authorization") auth: String, @Path("id") id: String): RestorePlan

    @Streaming
    @GET("api/device/v1/restores/{id}/files/{file}")
    suspend fun restoreFile(@Header("Authorization") auth: String, @Path("id") id: String, @Path("file") file: Long): ResponseBody

    @POST("api/device/v1/restores/{id}/report")
    suspend fun restoreReport(@Header("Authorization") auth: String, @Path("id") id: String, @Body body: RestoreReport): Response<ResponseBody>

    @POST("api/device/v1/restores/{id}/items")
    suspend fun restoreItems(@Header("Authorization") auth: String, @Path("id") id: String, @Body body: RestoreItems): Response<ResponseBody>
}

/** The server no longer accepts this phone: it was revoked or its session expired. */
class NotAuthorizedException : Exception()

class ServerClient(private val preferences: Preferences) {
    private val http = OkHttpClient.Builder()
        .connectTimeout(20, TimeUnit.SECONDS)
        // A restore may wait while the server extracts and verifies a large file.
        .readTimeout(5, TimeUnit.MINUTES)
        .writeTimeout(2, TimeUnit.MINUTES)
        .build()
    private val refreshing = Mutex()

    /** [renewAt] is on the clock of [SystemClock.elapsedRealtime], which nobody can change. */
    private class Access(val token: String, val renewAt: Long)

    @Volatile
    private var access: Access? = null

    @Volatile
    private var cached: Pair<String, CompanionApi>? = null

    val isPaired: Boolean get() = preferences.serverUrl != null && preferences.refreshToken != null

    private fun api(url: String): CompanionApi {
        cached?.let { (known, api) -> if (known == url) return api }
        return Retrofit.Builder()
            .baseUrl(url.trimEnd('/') + "/")
            .client(http)
            .addConverterFactory(json.asConverterFactory("application/json".toMediaType()))
            .build()
            .create(CompanionApi::class.java)
            .also { cached = url to it }
    }

    suspend fun enroll(url: String, request: EnrollRequest) {
        val tokens = api(url).enroll(request)
        preferences.pair(url, tokens.refreshToken)
        access = accessFrom(tokens)
    }

    fun forget() {
        access = null
        preferences.unpair()
    }

    /**
     * Run an authenticated request with an access token that is not about to expire.
     *
     * Waiting for the server to refuse it is not enough: the answer comes before the end of a large chunk, and
     * the connection closed halfway looks like a network failure. It is still renewed once if refused.
     */
    suspend fun <T> call(request: suspend CompanionApi.(auth: String) -> T): T {
        val api = api(preferences.serverUrl ?: throw NotAuthorizedException())
        val token = access?.takeIf { SystemClock.elapsedRealtime() < it.renewAt }?.token ?: refresh(api, access?.token)
        return try {
            api.request("Bearer $token")
        } catch (error: HttpException) {
            if (error.code() != 401) throw error
            api.request("Bearer ${refresh(api, token)}")
        }
    }

    private suspend fun refresh(api: CompanionApi, rejected: String?): String = refreshing.withLock {
        // Another coroutine may have refreshed it while this one was waiting.
        access?.takeIf { it.token != rejected }?.let { return it.token }
        val refreshToken = preferences.refreshToken ?: throw NotAuthorizedException()
        val tokens = try {
            api.refresh(RefreshRequest(refreshToken))
        } catch (error: HttpException) {
            throw if (error.code() == 401) NotAuthorizedException() else error
        }
        preferences.refreshToken = tokens.refreshToken
        access = accessFrom(tokens)
        tokens.accessToken
    }

    private fun accessFrom(tokens: Tokens): Access {
        val margin = minOf(60, tokens.expiresInSeconds / 4)
        return Access(tokens.accessToken, SystemClock.elapsedRealtime() + (tokens.expiresInSeconds - margin) * 1000)
    }

    companion object {
        val json = Json {
            ignoreUnknownKeys = true
            encodeDefaults = true
        }
    }
}
