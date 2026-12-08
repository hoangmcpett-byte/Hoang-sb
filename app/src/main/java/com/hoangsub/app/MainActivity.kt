package com.hoangsub.app

import android.net.Uri
import android.provider.OpenableColumns
import android.media.MediaPlayer
import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.compose.setContent
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.itemsIndexed
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.*
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import kotlinx.coroutines.launch
import com.hoangsub.app.network.HoangSubApi
import com.hoangsub.app.network.SecureApiSettings
import org.json.JSONArray
import org.json.JSONObject
import java.io.File

private val Bg = Color(0xFF101014)
private val Surface = Color(0xFF1B1B23)
private val Purple = Color(0xFF9B7BFF)
private val Blue = Color(0xFF5D9CFF)
private val Muted = Color(0xFFAAA9B5)

class MainActivity : ComponentActivity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContent { HoangSubApp() }
    }
}

@Composable
private fun HoangSubApp() {
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    var tab by remember { mutableStateOf(0) }
    var page by remember { mutableStateOf("home") }
    var selectedVideo by remember { mutableStateOf<Uri?>(null) }
    var videoName by remember { mutableStateOf("") }
    var videoFileId by remember { mutableStateOf("") }
    var importedAudioId by remember { mutableStateOf("") }
    var renderedVideoPath by remember { mutableStateOf("") }
    var srtName by remember { mutableStateOf("") }
    var cues by remember { mutableStateOf(listOf<SubtitleCue>()) }
    var projectName by remember { mutableStateOf("Dự án chưa đặt tên") }
    var status by remember { mutableStateOf("Sẵn sàng") }
    val secureSettings = remember { SecureApiSettings(context) }
    var backendUrl by remember { mutableStateOf(secureSettings.backendUrl) }
    var backendToken by remember { mutableStateOf(secureSettings.appToken) }
    var targetLanguage by remember { mutableStateOf(secureSettings.targetLanguage) }
    var voiceProvider by remember { mutableStateOf(secureSettings.voiceProvider) }
    var voiceId by remember { mutableStateOf(secureSettings.voiceId) }
    var previewPlayer by remember { mutableStateOf<MediaPlayer?>(null) }
    DisposableEffect(Unit) {
        onDispose { previewPlayer?.release(); previewPlayer = null }
    }
    var voiceText by remember { mutableStateOf("Xin chào, đây là giọng đọc thử của HOANG SUB.") }
    var voiceBusy by remember { mutableStateOf(false) }
    var generatedAudioId by remember { mutableStateOf("") }
    var originalAudioVolume by remember { mutableFloatStateOf(0.15f) }
    var dubbedAudioVolume by remember { mutableFloatStateOf(1.0f) }

    val pickVideo = rememberLauncherForActivityResult(ActivityResultContracts.GetContent()) { uri ->
        if (uri != null) {
            selectedVideo = uri
            videoName = queryDisplayName(context, uri) ?: "Video đã chọn"
            projectName = videoName.substringBeforeLast('.', videoName)
            status = "Đã chọn video"
        }
    }
    val pickAudio = rememberLauncherForActivityResult(ActivityResultContracts.GetContent()) { uri ->
        if (uri != null) scope.launch {
            status = "Đang tải audio lên máy chủ..."
            try {
                val local = withContext(Dispatchers.IO) {
                    copyUriToCache(context, uri, "hoang_audio", ".mp3")
                }
                val uploaded = HoangSubApi(backendUrl, backendToken).upload(local)
                importedAudioId = uploaded.getString("file_id")
                local.delete()
                status = "Đã nhập audio. Có thể ghép vào video đã tải lên."
            } catch (e: Exception) { status = "Lỗi nhập audio: ${e.message ?: "Không rõ lỗi"}" }
        }
    }

    val pickSrt = rememberLauncherForActivityResult(ActivityResultContracts.OpenDocument()) { uri ->
        if (uri != null) {
            runCatching { context.contentResolver.takePersistableUriPermission(uri, android.content.Intent.FLAG_GRANT_READ_URI_PERMISSION) }
            val content = runCatching { context.contentResolver.openInputStream(uri)?.bufferedReader(Charsets.UTF_8)?.use { it.readText() } }.getOrNull().orEmpty()
            cues = Srt.parse(content)
            srtName = uri.lastPathSegment?.substringAfterLast('/') ?: "Phụ đề.srt"
            projectName = srtName.substringBeforeLast('.', srtName)
            status = if (cues.isEmpty()) "Không đọc được phụ đề SRT" else "Đã nhập ${cues.size} đoạn phụ đề"
            page = "editor"
        }
    }
    val saveVideo = rememberLauncherForActivityResult(ActivityResultContracts.CreateDocument("video/mp4")) { uri ->
        if (uri != null && renderedVideoPath.isNotBlank()) scope.launch {
            status = "Đang tải video về điện thoại..."
            val temp = File(context.cacheDir, "hoang_sub_export_${System.currentTimeMillis()}.mp4")
            try {
                HoangSubApi(backendUrl, backendToken).downloadFile(renderedVideoPath, temp)
                withContext(Dispatchers.IO) {
                    context.contentResolver.openOutputStream(uri)?.use { output -> temp.inputStream().use { it.copyTo(output) } }
                        ?: error("Không thể tạo file đích")
                }
                status = "Đã lưu video MP4 vào điện thoại"
            } catch (e: Exception) { status = "Lỗi tải video: ${e.message ?: "Không rõ lỗi"}" }
            finally { temp.delete() }
        }
    }

    val saveGeneratedAudio = rememberLauncherForActivityResult(ActivityResultContracts.CreateDocument("audio/mpeg")) { uri ->
        if (uri != null && generatedAudioId.isNotBlank()) scope.launch {
            val temp = File(context.cacheDir, "hoang_voice_${System.currentTimeMillis()}.mp3")
            try {
                HoangSubApi(backendUrl, backendToken).downloadAudio(generatedAudioId, temp, "mp3")
                withContext(Dispatchers.IO) { context.contentResolver.openOutputStream(uri)?.use { out -> temp.inputStream().use { it.copyTo(out) } } ?: error("Không thể lưu MP3") }
                status = "Đã lưu MP3"
            } catch (e: Exception) { status = "Lỗi lưu MP3: ${e.message}" } finally { temp.delete() }
        }
    }
    val saveGeneratedWav = rememberLauncherForActivityResult(ActivityResultContracts.CreateDocument("audio/wav")) { uri ->
        if (uri != null && generatedAudioId.isNotBlank()) scope.launch {
            val temp = File(context.cacheDir, "hoang_voice_${System.currentTimeMillis()}.wav")
            try {
                HoangSubApi(backendUrl, backendToken).downloadAudio(generatedAudioId, temp, "wav")
                withContext(Dispatchers.IO) { context.contentResolver.openOutputStream(uri)?.use { out -> temp.inputStream().use { it.copyTo(out) } } ?: error("Không thể lưu WAV") }
                status = "Đã lưu WAV"
            } catch (e: Exception) { status = "Lỗi lưu WAV: ${e.message}" } finally { temp.delete() }
        }
    }

    val saveSrt = rememberLauncherForActivityResult(ActivityResultContracts.CreateDocument("application/x-subrip")) { uri ->
        if (uri != null) {
            status = runCatching {
                context.contentResolver.openOutputStream(uri)?.bufferedWriter(Charsets.UTF_8)?.use { it.write(Srt.serialize(cues)) }
                    ?: error("Không thể tạo file SRT")
                "Đã xuất file SRT"
            }.getOrElse { "Lỗi xuất SRT: ${it.message ?: "Không rõ lỗi"}" }
        }
    }

    MaterialTheme(colorScheme = darkColorScheme(
        background = Bg, surface = Surface, primary = Purple, secondary = Blue,
        onBackground = Color.White, onSurface = Color.White
    )) {
        Scaffold(
            containerColor = Bg,
            bottomBar = {
                NavigationBar(containerColor = Color(0xFF17171E), contentColor = Color.White) {
                    val items = listOf("Trang chủ", "Dự án", "Công cụ", "Cài đặt")
                    val icons = listOf(Icons.Default.Home, Icons.Default.Folder, Icons.Default.Build, Icons.Default.Settings)
                    items.forEachIndexed { index, label ->
                        NavigationBarItem(selected = tab == index, onClick = { tab = index; page = when(index) { 0 -> "home"; 1 -> "projects"; 2 -> "tools"; else -> "settings" } },
                            icon = { Icon(icons[index], contentDescription = label) }, label = { Text(label, fontSize = 10.sp) },
                            colors = NavigationBarItemDefaults.colors(selectedIconColor = Purple, indicatorColor = Purple.copy(alpha = .16f), selectedTextColor = Purple, unselectedTextColor = Muted))
                    }
                }
            }
        ) { padding ->
            Column(Modifier.fillMaxSize().padding(padding).background(Bg)) {
                when (page) {
                    "home" -> HomeScreen(projectName, status, onNew = { page = "new" }, onVideo = { pickVideo.launch("video/*") }, onSrt = { pickSrt.launch(arrayOf("application/x-subrip", "text/plain", "application/octet-stream")) }, onProjects = { tab = 1; page = "projects" }, onTools = { tab = 2; page = "tools" })
                    "new" -> NewProjectScreen(videoName, onBack = { page = "home" }, onPickVideo = { pickVideo.launch("video/*") }, onPickSrt = { pickSrt.launch(arrayOf("application/x-subrip", "text/plain", "application/octet-stream")) }, onEditor = { page = "editor" }, onStart = {
                        if (selectedVideo == null) { status = "Hãy chọn video trước" }
                        else if (backendUrl.isBlank()) { status = "Hãy cấu hình backend trong Cài đặt" }
                        else scope.launch {
                            status = "Đang tải video lên máy chủ..."
                            try {
                                val local = withContext(Dispatchers.IO) {
                                    copyUriToCache(context, selectedVideo!!, "hoang_video", ".mp4")
                                }
                                val api = HoangSubApi(backendUrl, backendToken)
                                val uploaded = api.upload(local); videoFileId = uploaded.getString("file_id")
                                local.delete()
                                status = "Video đã tải lên. Đang nhận dạng giọng nói bằng Whisper..."
                                val result = api.transcribe(videoFileId)
                                cues = Srt.parse(result.optString("srt"))
                                status = "Whisper nhận dạng xong ${cues.size} đoạn • Ngôn ngữ: ${result.optString("language")}"; page = "editor"
                            } catch (e: Exception) { status = "Lỗi xử lý: ${e.message ?: "Không rõ lỗi"}" }
                        }
                    })
                    "editor" -> EditorScreen(cues = cues, onChange = { cues = it }, originalVolume = originalAudioVolume, onOriginalVolume = { originalAudioVolume = it }, dubbedVolume = dubbedAudioVolume, onDubbedVolume = { dubbedAudioVolume = it }, onBack = { page = "home" }, onSave = { saveSrt.launch("${projectName}.srt") }, onFix = { cues = Srt.fixLineBreaks(cues); status = "Đã chuẩn hóa xuống dòng" },
                        onTranslate = {
                            if (backendUrl.isBlank()) status = "Hãy cấu hình backend trong Cài đặt"
                            else scope.launch {
                                status = "Đang dịch phụ đề..."
                                try {
                                    val arr = JSONArray(); cues.forEach { c -> arr.put(JSONObject().put("index",c.index).put("start",c.start).put("end",c.end).put("text",c.text)) }
                                    val result = HoangSubApi(backendUrl,backendToken).translate(arr,"auto",targetLanguage)
                                    val translated = result.getJSONArray("cues")
                                    cues = (0 until translated.length()).map { i -> val o=translated.getJSONObject(i); SubtitleCue(i+1,o.optString("start"),o.optString("end"),o.optString("text")) }
                                    status = "Đã dịch ${cues.size} đoạn sang $targetLanguage"
                                } catch(e:Exception) { status = "Lỗi dịch: ${e.message ?: "Không rõ lỗi"}" }
                            }
                        },
                        onRender = {
                            if (videoFileId.isBlank()) status = "Hãy tạo phụ đề từ video trong Dự án mới trước"
                            else scope.launch {
                                status = "Đang tạo giọng AI và render video..."
                                try {
                                    val validation = Srt.validate(cues)
                                    if (importedAudioId.isBlank() && validation.isNotEmpty()) error(validation.first())
                                    val arr=JSONArray(); cues.forEach { c -> arr.put(JSONObject().put("index",c.index).put("start",c.start).put("end",c.end).put("text",c.text)) }
                                    val payload = JSONObject().put("video_id",videoFileId).put("cues",arr).put("provider",voiceProvider).put("voice_id",voiceId).put("original_audio_volume",originalAudioVolume.toDouble()).put("translated_audio_volume",dubbedAudioVolume.toDouble()).put("output_resolution","original")
                                    if (importedAudioId.isNotBlank()) payload.put("audio_id", importedAudioId)
                                    val result=HoangSubApi(backendUrl,backendToken).render(payload)
                                    renderedVideoPath = result.optString("download_url")
                                    status = "Render hoàn tất. Chọn nơi lưu video MP4."
                                    saveVideo.launch("HOANG_SUB_${System.currentTimeMillis()}.mp4")
                                } catch(e:Exception) { status = "Lỗi render: ${e.message ?: "Không rõ lỗi"}" }
                            }
                        })
                    "projects" -> ProjectsScreen(projectName, videoName, srtName, onOpen = { page = if (cues.isNotEmpty()) "editor" else "new" }, onNew = { page = "new" })
                    "tools" -> ToolsScreen(onSrt = { pickSrt.launch(arrayOf("application/x-subrip", "text/plain", "application/octet-stream")) }, onVoice = { page = "voice" }, onImportAudio = { pickAudio.launch("audio/*") }, audioImported = importedAudioId.isNotBlank())
                    "voice" -> VoiceStudioScreen(text = voiceText, onText = { voiceText = it }, provider = voiceProvider, onProvider = { voiceProvider = it }, voiceId = voiceId, onVoiceId = { voiceId = it }, busy = voiceBusy, hasAudio = generatedAudioId.isNotBlank(), onSaveMp3 = { saveGeneratedAudio.launch("HOANG_SUB_voice.mp3") }, onSaveWav = { saveGeneratedWav.launch("HOANG_SUB_voice.wav") }, onBack = { page = "tools" }, onGenerate = {
                        if (backendUrl.isBlank()) status = "Hãy cấu hình backend trong Cài đặt"
                        else scope.launch {
                            voiceBusy = true; status = "Đang tạo giọng AI..."
                            try {
                                val api = HoangSubApi(backendUrl, backendToken)
                                val result = api.synthesize(voiceText, voiceProvider, voiceId)
                                val audioId = result.getString("audio_id")
                                generatedAudioId = audioId
                                val audioFile = File(context.cacheDir, "hoang_preview_$audioId.mp3")
                                api.downloadAudio(audioId, audioFile)
                                withContext(Dispatchers.Main) {
                                    previewPlayer?.release()
                                    val player = MediaPlayer()
                                    previewPlayer = player
                                    player.setDataSource(audioFile.absolutePath)
                                    player.setOnPreparedListener { it.start() }
                                    player.setOnCompletionListener { finished -> finished.release(); if (previewPlayer === finished) previewPlayer = null }
                                    player.setOnErrorListener { failed, _, _ -> failed.release(); if (previewPlayer === failed) previewPlayer = null; true }
                                    player.prepareAsync()
                                }
                                status = "Đã tạo và phát thử giọng AI"
                            } catch (e: Exception) { status = "Lỗi tạo giọng: ${e.message ?: "Không rõ lỗi"}" }
                            finally { voiceBusy = false }
                        }
                    })
                    "settings" -> SettingsScreen(backendUrl, { backendUrl = it }, backendToken, { backendToken = it }, targetLanguage, { targetLanguage = it }, voiceProvider, { voiceProvider = it }, voiceId, { voiceId = it },
                        onSave = {
                            secureSettings.backendUrl = backendUrl
                            secureSettings.appToken = backendToken
                            secureSettings.targetLanguage = targetLanguage
                            secureSettings.voiceProvider = voiceProvider
                            secureSettings.voiceId = voiceId
                            status = "Đã lưu cấu hình an toàn"
                        },
                        onTest = {
                            scope.launch {
                                status = "Đang kiểm tra kết nối..."
                                try {
                                    val result = HoangSubApi(backendUrl, backendToken).ping()
                                    if (!result.optBoolean("ffmpeg") || !result.optBoolean("ffprobe")) error("Máy chủ thiếu FFmpeg hoặc FFprobe")
                                    status = "Kết nối backend và xác thực token thành công"
                                }
                                catch (e: Exception) { status = "Lỗi kết nối: ${e.message ?: "Không rõ lỗi"}" }
                            }
                        })
                    else -> HomeScreen(projectName, status, onNew = { page = "new" }, onVideo = { pickVideo.launch("video/*") }, onSrt = { pickSrt.launch(arrayOf("application/x-subrip", "text/plain", "application/octet-stream")) }, onProjects = { page = "projects" }, onTools = { page = "tools" })
                }
            }
        }
    }
}

private fun queryDisplayName(context: android.content.Context, uri: Uri): String? {
    return runCatching {
        context.contentResolver.query(uri, arrayOf(OpenableColumns.DISPLAY_NAME), null, null, null)?.use { cursor ->
            if (cursor.moveToFirst()) cursor.getString(cursor.getColumnIndexOrThrow(OpenableColumns.DISPLAY_NAME)) else null
        }
    }.getOrNull()
}

private fun copyUriToCache(context: android.content.Context, uri: Uri, prefix: String, fallbackExtension: String): File {
    val displayName = queryDisplayName(context, uri).orEmpty()
    val extension = displayName.substringAfterLast('.', "").lowercase().takeIf { it.matches(Regex("[a-z0-9]{2,8}")) }
        ?.let { ".$it" } ?: fallbackExtension
    val destination = File(context.cacheDir, "${prefix}_${System.currentTimeMillis()}$extension")
    try {
        context.contentResolver.openInputStream(uri)?.use { input -> destination.outputStream().use { output -> input.copyTo(output) } }
            ?: error("Không đọc được tệp đã chọn")
        if (destination.length() == 0L) error("Tệp được chọn đang trống")
        return destination
    } catch (error: Exception) {
        destination.delete()
        throw error
    }
}

@Composable
private fun Header(title: String, subtitle: String? = null, back: (() -> Unit)? = null) {
    Row(Modifier.fillMaxWidth().padding(horizontal = 20.dp, vertical = 18.dp), verticalAlignment = Alignment.CenterVertically) {
        if (back != null) { IconButton(onClick = back) { Icon(Icons.Default.ArrowBack, null, tint = Color.White) } }
        Column(Modifier.weight(1f)) {
            Text(title, fontSize = 23.sp, fontWeight = FontWeight.Bold, color = Color.White)
            if (subtitle != null) Text(subtitle, color = Muted, fontSize = 12.sp)
        }
        if (back == null) Text("HS", color = Purple, fontWeight = FontWeight.ExtraBold, fontSize = 19.sp, modifier = Modifier.background(Surface, RoundedCornerShape(12.dp)).padding(12.dp))
    }
}

@Composable
private fun HomeScreen(project: String, status: String, onNew: () -> Unit, onVideo: () -> Unit, onSrt: () -> Unit, onProjects: () -> Unit, onTools: () -> Unit) {
    LazyColumn(Modifier.fillMaxSize(), contentPadding = PaddingValues(bottom = 20.dp)) {
        item { Header("HOANG SUB", "Trợ lý dịch video và phụ đề bằng AI") }
        item {
            Column(Modifier.padding(horizontal = 18.dp).fillMaxWidth().background(Surface, RoundedCornerShape(22.dp)).padding(18.dp)) {
                Text("Biến video thành nội dung đa ngôn ngữ", color = Color.White, fontSize = 19.sp, fontWeight = FontWeight.Bold)
                Spacer(Modifier.height(8.dp)); Text("Nhập video hoặc phụ đề để bắt đầu dự án của bạn.", color = Muted, fontSize = 13.sp)
                Spacer(Modifier.height(16.dp))
                Button(onClick = onNew, modifier = Modifier.fillMaxWidth().height(50.dp), shape = RoundedCornerShape(14.dp)) { Icon(Icons.Default.Add, null); Spacer(Modifier.width(8.dp)); Text("TẠO DỰ ÁN MỚI", fontWeight = FontWeight.Bold) }
            }
        }
        item { Text("CHỨC NĂNG", color = Muted, fontSize = 11.sp, fontWeight = FontWeight.Bold, modifier = Modifier.padding(start = 20.dp, top = 24.dp, bottom = 10.dp)) }
        item {
            Column(Modifier.padding(horizontal = 18.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
                Row(horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                    FeatureCard("DỊCH VIDEO", "Chọn video và phụ đề", Icons.Default.Translate, Purple, Modifier.weight(1f), onVideo)
                    FeatureCard("TẠO GIỌNG AI", "ElevenLabs / Vbee", Icons.Default.RecordVoiceOver, Blue, Modifier.weight(1f), onTools)
                }
                Row(horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                    FeatureCard("CHỈNH SỬA SRT", "Sửa và xuất phụ đề", Icons.Default.Subtitles, Blue, Modifier.weight(1f), onSrt)
                    FeatureCard("DỰ ÁN CỦA TÔI", "Mở dự án gần đây", Icons.Default.FolderOpen, Purple, Modifier.weight(1f), onProjects)
                }
            }
        }
        item { Row(Modifier.fillMaxWidth().padding(horizontal = 20.dp, vertical = 20.dp), verticalAlignment = Alignment.CenterVertically) { Text("DỰ ÁN GẦN ĐÂY", color = Color.White, fontWeight = FontWeight.Bold); Spacer(Modifier.weight(1f)); Text("Xem tất cả", color = Purple, modifier = Modifier.clickable(onClick = onProjects)) } }
        item { Row(Modifier.padding(horizontal = 18.dp).fillMaxWidth().background(Surface, RoundedCornerShape(16.dp)).clickable(onClick = onProjects).padding(15.dp), verticalAlignment = Alignment.CenterVertically) { Icon(Icons.Default.Movie, null, tint = Purple); Spacer(Modifier.width(12.dp)); Column(Modifier.weight(1f)) { Text(project, color = Color.White, fontWeight = FontWeight.SemiBold); Text(status, color = Muted, fontSize = 12.sp) }; Icon(Icons.Default.ChevronRight, null, tint = Muted) } }
    }
}

@Composable
private fun FeatureCard(title: String, desc: String, icon: androidx.compose.ui.graphics.vector.ImageVector, tint: Color, modifier: Modifier, onClick: () -> Unit) {
    Column(modifier.background(Surface, RoundedCornerShape(17.dp)).clickable(onClick = onClick).padding(14.dp).height(92.dp), verticalArrangement = Arrangement.SpaceBetween) {
        Icon(icon, null, tint = tint, modifier = Modifier.size(25.dp)); Column { Text(title, color = Color.White, fontSize = 12.sp, fontWeight = FontWeight.Bold); Text(desc, color = Muted, fontSize = 10.sp) }
    }
}

@Composable
private fun NewProjectScreen(videoName: String, onBack: () -> Unit, onPickVideo: () -> Unit, onPickSrt: () -> Unit, onEditor: () -> Unit, onStart: () -> Unit) {
    Header("Dự án mới", "Bắt đầu bằng video hoặc file phụ đề", onBack)
    Column(Modifier.fillMaxWidth().padding(18.dp), verticalArrangement = Arrangement.spacedBy(12.dp)) {
        ActionRow("Chọn video", videoName.ifBlank { "MP4, MOV, MKV..." }, Icons.Default.VideoLibrary, onPickVideo)
        ActionRow("Nhập phụ đề SRT", "Chọn file .srt từ thiết bị", Icons.Default.Subtitles, onPickSrt)
        Text("QUY TRÌNH", color = Muted, fontSize = 11.sp, fontWeight = FontWeight.Bold, modifier = Modifier.padding(top = 12.dp))
        listOf("1. Chọn video hoặc phụ đề", "2. Kiểm tra và chỉnh sửa nội dung", "3. Cấu hình dịch và giọng đọc", "4. Xuất thành phẩm").forEach { Text(it, color = Color.White, modifier = Modifier.fillMaxWidth().background(Surface, RoundedCornerShape(12.dp)).padding(15.dp)) }
        Spacer(Modifier.height(8.dp)); Button(onClick = onStart, modifier = Modifier.fillMaxWidth().height(50.dp), shape = RoundedCornerShape(14.dp)) { Text("TIẾP TỤC") }
        OutlinedButton(onClick = onEditor, modifier = Modifier.fillMaxWidth()) { Text("MỞ TRÌNH CHỈNH SỬA SRT") }
    }
}

@Composable
private fun ActionRow(title: String, detail: String, icon: androidx.compose.ui.graphics.vector.ImageVector, onClick: () -> Unit) {
    Row(Modifier.fillMaxWidth().background(Surface, RoundedCornerShape(15.dp)).clickable(onClick = onClick).padding(16.dp), verticalAlignment = Alignment.CenterVertically) { Icon(icon, null, tint = Purple); Spacer(Modifier.width(13.dp)); Column(Modifier.weight(1f)) { Text(title, color = Color.White, fontWeight = FontWeight.SemiBold); Text(detail, color = Muted, fontSize = 12.sp) }; Icon(Icons.Default.ChevronRight, null, tint = Muted) }
}

@Composable
private fun EditorScreen(cues: List<SubtitleCue>, onChange: (List<SubtitleCue>) -> Unit, originalVolume: Float, onOriginalVolume: (Float) -> Unit, dubbedVolume: Float, onDubbedVolume: (Float) -> Unit, onBack: () -> Unit, onSave: () -> Unit, onFix: () -> Unit, onTranslate: () -> Unit, onRender: () -> Unit) {
    var findText by remember { mutableStateOf("") }
    var replaceText by remember { mutableStateOf("") }
    Header("Chỉnh sửa SRT", "${cues.size} đoạn phụ đề", onBack)
    Row(Modifier.fillMaxWidth().padding(horizontal = 14.dp), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
        OutlinedButton(onClick = onFix, modifier = Modifier.weight(1f)) { Icon(Icons.Default.FormatLineSpacing, null); Spacer(Modifier.width(5.dp)); Text("Sửa dòng") }
        Button(onClick = onSave, modifier = Modifier.weight(1f)) { Icon(Icons.Default.Save, null); Spacer(Modifier.width(5.dp)); Text("Xuất SRT") }
    }
    Row(Modifier.fillMaxWidth().padding(horizontal = 14.dp, vertical = 6.dp), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
        OutlinedButton(onClick = onTranslate, modifier = Modifier.weight(1f)) { Icon(Icons.Default.Translate, null); Spacer(Modifier.width(4.dp)); Text("Dịch AI") }
        Button(onClick = onRender, modifier = Modifier.weight(1f)) { Icon(Icons.Default.Movie, null); Spacer(Modifier.width(4.dp)); Text("Tạo video AI") }
    }
    Row(Modifier.fillMaxWidth().padding(horizontal = 14.dp), horizontalArrangement = Arrangement.spacedBy(6.dp), verticalAlignment = Alignment.CenterVertically) {
        OutlinedTextField(value = findText, onValueChange = { findText = it }, modifier = Modifier.weight(1f), singleLine = true, label = { Text("Tìm") })
        OutlinedTextField(value = replaceText, onValueChange = { replaceText = it }, modifier = Modifier.weight(1f), singleLine = true, label = { Text("Thay bằng") })
    }
    OutlinedButton(onClick = { if (findText.isNotEmpty()) onChange(cues.map { it.copy(text = it.text.replace(findText, replaceText, ignoreCase = true)) }) }, enabled = findText.isNotEmpty(), modifier = Modifier.fillMaxWidth().padding(horizontal = 14.dp)) { Text("THAY THẾ TẤT CẢ") }
    Column(Modifier.fillMaxWidth().padding(horizontal = 18.dp)) {
        Text("Âm thanh gốc: ${(originalVolume * 100).toInt()}%", color = Muted, fontSize = 12.sp)
        Slider(value = originalVolume, onValueChange = onOriginalVolume, valueRange = 0f..1f)
        Text("Giọng dịch: ${(dubbedVolume * 100).toInt()}%", color = Muted, fontSize = 12.sp)
        Slider(value = dubbedVolume, onValueChange = onDubbedVolume, valueRange = 0f..2f)
    }
    if (cues.isEmpty()) {
        Column(Modifier.fillMaxSize().padding(24.dp), horizontalAlignment = Alignment.CenterHorizontally, verticalArrangement = Arrangement.Center) { Icon(Icons.Default.Subtitles, null, tint = Purple, modifier = Modifier.size(48.dp)); Spacer(Modifier.height(12.dp)); Text("Chưa có phụ đề", color = Color.White, fontWeight = FontWeight.Bold); Text("Quay lại và nhập file SRT để chỉnh sửa.", color = Muted, fontSize = 13.sp) }
    } else {
        LazyColumn(Modifier.fillMaxSize(), contentPadding = PaddingValues(14.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
            itemsIndexed(cues, key = { _, cue -> cue.index }) { index, cue ->
                Column(Modifier.fillMaxWidth().background(Surface, RoundedCornerShape(14.dp)).padding(13.dp)) {
                    Text("#${cue.index} • Mốc thời gian (HH:MM:SS,mmm)", color = Purple, fontWeight = FontWeight.Bold, fontSize = 12.sp)
                    Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                        OutlinedTextField(value = cue.start, onValueChange = { value -> onChange(cues.toMutableList().also { it[index] = cue.copy(start = value) }) }, modifier = Modifier.weight(1f), singleLine = true, textStyle = androidx.compose.ui.text.TextStyle(fontSize = 11.sp, color = Color.White), label = { Text("Bắt đầu") })
                        OutlinedTextField(value = cue.end, onValueChange = { value -> onChange(cues.toMutableList().also { it[index] = cue.copy(end = value) }) }, modifier = Modifier.weight(1f), singleLine = true, textStyle = androidx.compose.ui.text.TextStyle(fontSize = 11.sp, color = Color.White), label = { Text("Kết thúc") })
                    }
                    Spacer(Modifier.height(8.dp))
                    OutlinedTextField(value = cue.text, onValueChange = { value -> onChange(cues.toMutableList().also { it[index] = cue.copy(text = value) }) }, modifier = Modifier.fillMaxWidth(), minLines = 2, textStyle = androidx.compose.ui.text.TextStyle(fontSize = 14.sp, color = Color.White), colors = OutlinedTextFieldDefaults.colors(focusedBorderColor = Purple, unfocusedBorderColor = Color(0xFF42424D)), label = { Text("Nội dung phụ đề") })
                    Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
                        Row {
                            if (index > 0) TextButton(onClick = { onChange(Srt.mergeWithPrevious(cues, index)) }) { Text("Gộp đoạn trước") }
                            TextButton(onClick = { onChange(Srt.splitCue(cues, index)) }, enabled = cue.text.trim().split(Regex("\\s+")).size > 1) { Text("Tách đoạn") }
                        }
                        TextButton(onClick = { onChange(cues.toMutableList().also { it.removeAt(index) }.mapIndexed { i, c -> c.copy(index = i + 1) }) }) { Text("Xóa đoạn", color = Color(0xFFFF7777)) }
                    }
                }
            }
        }
    }
}

@Composable
private fun ProjectsScreen(project: String, video: String, srt: String, onOpen: () -> Unit, onNew: () -> Unit) {
    Header("Dự án của tôi", "Quản lý các nội dung đang làm")
    Column(Modifier.padding(18.dp), verticalArrangement = Arrangement.spacedBy(12.dp)) {
        if (video.isBlank() && srt.isBlank()) Text("Chưa có dự án nào. Tạo dự án mới để bắt đầu.", color = Muted)
        else ActionRow(project, listOf(video, srt).filter { it.isNotBlank() }.joinToString(" • "), Icons.Default.Movie, onOpen)
        Button(onClick = onNew, modifier = Modifier.fillMaxWidth()) { Icon(Icons.Default.Add, null); Text("  Tạo dự án mới") }
    }
}

@Composable
private fun ToolsScreen(onSrt: () -> Unit, onVoice: () -> Unit, onImportAudio: () -> Unit, audioImported: Boolean) {
    Header("Công cụ", "Các tiện ích xử lý nội dung")
    Column(Modifier.padding(18.dp), verticalArrangement = Arrangement.spacedBy(12.dp)) {
        ActionRow("Trình chỉnh sửa SRT", "Nhập, sửa và xuất phụ đề", Icons.Default.Subtitles, onSrt)
        ActionRow("AI Voice Studio", "Tạo và nghe thử giọng ElevenLabs / Vbee", Icons.Default.RecordVoiceOver, onVoice)
        ActionRow("Nhập audio từ CapCut", if (audioImported) "Đã có audio — sẽ ưu tiên audio này khi render" else "Chọn MP3 / WAV để ghép vào video", Icons.Default.AudioFile, onImportAudio)
        Text("Audio nhập vào sẽ được tải lên backend để ghép vào video. Hãy dùng kết nối HTTPS khi chạy qua Internet.", color = Muted, fontSize = 12.sp)
    }
}

@Composable
private fun VoiceStudioScreen(text: String, onText: (String) -> Unit, provider: String, onProvider: (String) -> Unit, voiceId: String, onVoiceId: (String) -> Unit, busy: Boolean, hasAudio: Boolean, onSaveMp3: () -> Unit, onSaveWav: () -> Unit, onBack: () -> Unit, onGenerate: () -> Unit) {
    Header("AI Voice Studio", "Tạo audio thử từ văn bản", onBack)
    Column(Modifier.fillMaxSize().padding(18.dp), verticalArrangement = Arrangement.spacedBy(14.dp)) {
        var expanded by remember { mutableStateOf(false) }
        Box {
            OutlinedButton(onClick = { expanded = true }, modifier = Modifier.fillMaxWidth()) { Text(if (provider == "vbee") "Vbee" else "ElevenLabs"); Spacer(Modifier.weight(1f)); Icon(Icons.Default.ArrowDropDown, null) }
            DropdownMenu(expanded = expanded, onDismissRequest = { expanded = false }) {
                DropdownMenuItem(text = { Text("ElevenLabs") }, onClick = { onProvider("elevenlabs"); expanded = false })
                DropdownMenuItem(text = { Text("Vbee") }, onClick = { onProvider("vbee"); expanded = false })
            }
        }
        OutlinedTextField(value = voiceId, onValueChange = onVoiceId, modifier = Modifier.fillMaxWidth(), label = { Text("Voice ID / voice code") }, singleLine = true)
        OutlinedTextField(value = text, onValueChange = onText, modifier = Modifier.fillMaxWidth().weight(1f), label = { Text("Nội dung cần đọc") }, minLines = 5)
        Button(onClick = onGenerate, enabled = !busy && text.isNotBlank(), modifier = Modifier.fillMaxWidth().height(52.dp)) {
            if (busy) CircularProgressIndicator(modifier = Modifier.size(18.dp), strokeWidth = 2.dp) else Icon(Icons.Default.PlayArrow, null)
            Spacer(Modifier.width(8.dp)); Text(if (busy) "ĐANG TẠO GIỌNG..." else "TẠO VÀ NGHE THỬ")
        }
        if (hasAudio) Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            OutlinedButton(onClick = onSaveMp3, modifier = Modifier.weight(1f)) { Text("Lưu MP3") }
            OutlinedButton(onClick = onSaveWav, modifier = Modifier.weight(1f)) { Text("Lưu WAV") }
        }
    }
}

@Composable
private fun SettingsScreen(url: String, onUrl: (String) -> Unit, token: String, onToken: (String) -> Unit, language: String, onLanguage: (String) -> Unit, provider: String, onProvider: (String) -> Unit, voiceId: String, onVoiceId: (String) -> Unit, onSave: () -> Unit, onTest: () -> Unit) {
    Header("Cài đặt", "Thiết lập ứng dụng HOANG SUB")
    Column(Modifier.fillMaxWidth().padding(18.dp), verticalArrangement = Arrangement.spacedBy(14.dp)) {
        Text("BACKEND", color = Purple, fontSize = 11.sp, fontWeight = FontWeight.Bold)
        OutlinedTextField(value = url, onValueChange = onUrl, modifier = Modifier.fillMaxWidth(), label = { Text("Địa chỉ máy chủ API") }, placeholder = { Text("https://your-server.com") }, singleLine = true)
        OutlinedTextField(value = token, onValueChange = onToken, modifier = Modifier.fillMaxWidth(), label = { Text("Mã truy cập backend") }, singleLine = true)
        Text("Mã truy cập được mã hóa trên thiết bị. API key ElevenLabs/Vbee chỉ lưu ở máy chủ.", color = Muted, fontSize = 12.sp)
        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            OutlinedButton(onClick = onTest, modifier = Modifier.weight(1f)) { Text("Kiểm tra kết nối") }
            Button(onClick = onSave, modifier = Modifier.weight(1f)) { Text("Lưu cấu hình") }
        }
        Divider(color = Surface)
        Text("NHÀ CUNG CẤP GIỌNG AI", color = Purple, fontSize = 11.sp, fontWeight = FontWeight.Bold)
        var providerExpanded by remember { mutableStateOf(false) }
        Box {
            OutlinedButton(onClick = { providerExpanded = true }, modifier = Modifier.fillMaxWidth()) { Text(if (provider == "vbee") "Vbee" else "ElevenLabs"); Spacer(Modifier.weight(1f)); Icon(Icons.Default.ArrowDropDown, null) }
            DropdownMenu(expanded = providerExpanded, onDismissRequest = { providerExpanded = false }) {
                DropdownMenuItem(text = { Text("ElevenLabs") }, onClick = { onProvider("elevenlabs"); providerExpanded = false })
                DropdownMenuItem(text = { Text("Vbee") }, onClick = { onProvider("vbee"); providerExpanded = false })
            }
        }
        OutlinedTextField(value = voiceId, onValueChange = onVoiceId, modifier = Modifier.fillMaxWidth(), label = { Text(if (provider == "vbee") "Vbee voice code" else "ElevenLabs Voice ID") }, singleLine = true)
        Divider(color = Surface)
        Text("NGÔN NGỮ ĐÍCH MẶC ĐỊNH", color = Purple, fontSize = 11.sp, fontWeight = FontWeight.Bold)
        var expanded by remember { mutableStateOf(false) }
        Box {
            OutlinedButton(onClick = { expanded = true }, modifier = Modifier.fillMaxWidth()) { Text(language); Spacer(Modifier.weight(1f)); Icon(Icons.Default.ArrowDropDown, null) }
            DropdownMenu(expanded = expanded, onDismissRequest = { expanded = false }) {
                listOf("Tiếng Việt", "English", "中文", "日本語", "한국어", "Español", "Français").forEach { DropdownMenuItem(text = { Text(it) }, onClick = { onLanguage(it); expanded = false }) }
            }
        }
        Divider(color = Surface)
        Text("HOANG SUB • Phiên bản 0.2.0 Beta 1", color = Muted, fontSize = 12.sp)
        Text("Whisper, dịch thuật, TTS và render cần backend đang hoạt động cùng API credentials hợp lệ.", color = Muted, fontSize = 12.sp)
    }
}
