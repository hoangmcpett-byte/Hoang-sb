package com.hoangsub.app

data class SubtitleCue(val index: Int, val start: String, val end: String, val text: String)

object Srt {
    private val timePattern = Regex("(\\d{2}:\\d{2}:\\d{2},\\d{3})\\s*-->\\s*(\\d{2}:\\d{2}:\\d{2},\\d{3})")

    fun parse(source: String): List<SubtitleCue> {
        val normalized = source.removePrefix("\uFEFF").replace("\r\n", "\n").replace('\r', '\n').trim()
        if (normalized.isBlank()) return emptyList()
        return normalized.split(Regex("\\n\\s*\\n")).mapNotNull { block ->
            val lines = block.lines()
            val timeIndex = lines.indexOfFirst { timePattern.containsMatchIn(it) }
            if (timeIndex < 0) return@mapNotNull null
            val match = timePattern.find(lines[timeIndex]) ?: return@mapNotNull null
            val number = lines.take(timeIndex).lastOrNull()?.trim()?.toIntOrNull()
                ?: (1)
            val start = match.groupValues[1]
            val end = match.groupValues[2]
            val startMs = toMillis(start) ?: return@mapNotNull null
            val endMs = toMillis(end) ?: return@mapNotNull null
            if (endMs <= startMs) return@mapNotNull null
            val body = lines.drop(timeIndex + 1).joinToString("\n").trim()
            if (body.isBlank()) return@mapNotNull null
            SubtitleCue(number, start, end, body)
        }.mapIndexed { i, cue -> cue.copy(index = i + 1) }
    }

    fun serialize(cues: List<SubtitleCue>): String = cues.mapIndexed { i, cue ->
        "${i + 1}\n${cue.start} --> ${cue.end}\n${cue.text.trim()}"
    }.joinToString("\n\n").let { if (it.isBlank()) "" else "$it\n" }

    fun validate(cues: List<SubtitleCue>): List<String> {
        val errors = mutableListOf<String>()
        cues.forEachIndexed { index, cue ->
            val start = toMillis(cue.start)
            val end = toMillis(cue.end)
            if (start == null || end == null) errors += "Đoạn ${index + 1}: mốc thời gian không đúng định dạng"
            else if (end <= start) errors += "Đoạn ${index + 1}: thời điểm kết thúc phải sau thời điểm bắt đầu"
            if (cue.text.isBlank()) errors += "Đoạn ${index + 1}: nội dung đang trống"
        }
        return errors
    }

    fun fixLineBreaks(cues: List<SubtitleCue>): List<SubtitleCue> = cues.map { cue ->
        cue.copy(text = cue.text.replace(Regex("[\\t ]+"), " ").replace(Regex("\\n{2,}"), "\n").trim())
    }
    private fun toMillis(value: String): Long? {
        val m = Regex("(\\d{2}):(\\d{2}):(\\d{2})[,\\.](\\d{3})").matchEntire(value) ?: return null
        val (h, min, sec, ms) = m.destructured
        val hours = h.toLong(); val minutes = min.toLong(); val seconds = sec.toLong(); val millis = ms.toLong()
        if (minutes > 59 || seconds > 59 || millis > 999) return null
        return (((hours * 60 + minutes) * 60 + seconds) * 1000 + millis)
    }

    private fun fromMillis(value: Long): String {
        val total = value.coerceAtLeast(0)
        val h = total / 3_600_000
        val m = (total % 3_600_000) / 60_000
        val s = (total % 60_000) / 1_000
        val ms = total % 1_000
        return "%02d:%02d:%02d,%03d".format(h, m, s, ms)
    }

    fun mergeWithPrevious(cues: List<SubtitleCue>, index: Int): List<SubtitleCue> {
        if (index <= 0 || index >= cues.size) return cues
        val updated = cues.toMutableList()
        val previous = updated[index - 1]
        val current = updated[index]
        updated[index - 1] = previous.copy(end = current.end, text = listOf(previous.text.trim(), current.text.trim()).filter { it.isNotEmpty() }.joinToString(" "))
        updated.removeAt(index)
        return updated.mapIndexed { i, cue -> cue.copy(index = i + 1) }
    }

    fun splitCue(cues: List<SubtitleCue>, index: Int): List<SubtitleCue> {
        if (index !in cues.indices) return cues
        val cue = cues[index]
        val start = toMillis(cue.start) ?: return cues
        val end = toMillis(cue.end) ?: return cues
        val words = cue.text.trim().split(Regex("\\s+")).filter { it.isNotBlank() }
        if (words.size < 2 || end - start < 1_000) return cues
        val midpoint = (start + end) / 2
        val splitAt = (words.size / 2).coerceIn(1, words.lastIndex)
        val first = cue.copy(end = fromMillis(midpoint), text = words.take(splitAt).joinToString(" "))
        val second = cue.copy(start = fromMillis(midpoint), text = words.drop(splitAt).joinToString(" "))
        val updated = cues.toMutableList().also { it[index] = first; it.add(index + 1, second) }
        return updated.mapIndexed { i, item -> item.copy(index = i + 1) }
    }

}
