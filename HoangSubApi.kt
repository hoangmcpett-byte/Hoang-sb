package com.hoangsub.app.network

import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.MultipartBody
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.asRequestBody
import okhttp3.RequestBody.Companion.toRequestBody
import org.json.JSONArray
import org.json.JSONObject
import java.io.File
import java.net.URI
import java.util.concurrent.TimeUnit

/** Client for a privately hosted HOANG SUB backend. Provider API keys never belong here. */
class HoangSubApi(baseUrl: String, private val appToken: String) {
    private val base = baseUrl.trim().trimEnd('/')
    private val client = OkHttpClient.Builder()
        .connectTimeout(30, TimeUnit.SECONDS)
        .readTimeout(30, TimeUnit.MINUTES)
        .writeTimeout(30, TimeUnit.MINUTES)
        .build()

    private fun request(path: String): Request.Builder {
        require(base.isNotBlank()) { "Chưa cấu hình địa chỉ backend" }
        require(appToken.isNotBlank()) { "Chưa cấu hình mã truy cập backend" }
        require(path.startsWith("/api/") || path == "/health") { "Đường dẫn API không hợp lệ" }
        require(!path.contains("..")) { "Đường dẫn API không hợp lệ" }
        val parsed = URI(base)
        require(parsed.scheme == "https" || (parsed.scheme == "http" && (parsed.host == "10.0.2.2" || parsed.host == "127.0.0.1" || parsed.host == "localhost"))) {
            "Backend phải dùng HTTPS (HTTP chỉ được phép cho localhost khi phát triển)"
        }
        return Request.Builder().url("$base$path").header("Authorization", "Bearer $appToken")
    }

    suspend fun ping(): JSONObject = withContext(Dispatchers.IO) {
        execute(request("/api/status").get().build())
    }

    suspend fun upload(file: File): JSONObject = withContext(Dispatchers.IO) {
        val body = MultipartBody.Builder().setType(MultipartBody.FORM)
            .addFormDataPart("file", file.name, file.asRequestBody("application/octet-stream".toMediaType())).build()
        execute(request("/api/upload").post(body).build())
    }

    suspend fun transcribe(fileId: String, language: String? = null): JSONObject = withContext(Dispatchers.IO) {
        val suffix = language?.takeIf { it.isNotBlank() }?.let { "?language=$it" } ?: ""
        execute(request("/api/transcribe/$fileId$suffix").post(ByteArray(0).toRequestBody(null)).build())
    }

    suspend fun translate(cues: JSONArray, source: String, target: String): JSONObject = withContext(Dispatchers.IO) {
        val payload = JSONObject().put("cues", cues).put("source_language", source).put("target_language", target)
        execute(request("/api/translate").post(payload.toString().toRequestBody("application/json".toMediaType())).build())
    }

    suspend fun synthesize(text: String, provider: String, voiceId: String? = null, speed: Double = 1.0): JSONObject = withContext(Dispatchers.IO) {
        val payload = JSONObject().put("text", text).put("provider", provider).put("speed", speed)
        if (!voiceId.isNullOrBlank()) payload.put("voice_id", voiceId)
        execute(request("/api/tts").post(payload.toString().toRequestBody("application/json".toMediaType())).build())
    }

    suspend fun render(payload: JSONObject): JSONObject = withContext(Dispatchers.IO) {
        execute(request("/api/render").post(payload.toString().toRequestBody("application/json".toMediaType())).build())
    }

    suspend fun downloadAudio(audioId: String, destination: File, format: String = "mp3") = downloadFile("/api/audio/$audioId.$format", destination)

    suspend fun downloadFile(path: String, destination: File) = withContext(Dispatchers.IO) {
        val safePath = if (path.startsWith("/")) path else "/$path"
        val req = request(safePath).get().build()
        client.newCall(req).execute().use { response ->
            if (!response.isSuccessful) throw IllegalStateException("HOANG SUB API ${response.code}: ${response.body?.string().orEmpty().take(1200)}")
            response.body?.byteStream()?.use { input -> destination.outputStream().use { input.copyTo(it) } }
                ?: throw IllegalStateException("File response is empty")
        }
    }

    private fun execute(req: Request): JSONObject {
        client.newCall(req).execute().use { response ->
            val raw = response.body?.string().orEmpty()
            if (!response.isSuccessful) throw IllegalStateException("HOANG SUB API ${response.code}: ${raw.take(1200)}")
            return JSONObject(raw)
        }
    }
}
