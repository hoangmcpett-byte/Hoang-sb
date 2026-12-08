package com.hoangsub.app

import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class SrtTest {
    @Test fun parsesUtf8BomAndWindowsLineEndings() {
        val source = "\uFEFF1\r\n00:00:01,000 --> 00:00:02,500\r\nXin chào\r\n"
        val cues = Srt.parse(source)
        assertEquals(1, cues.size)
        assertEquals("Xin chào", cues.first().text)
    }

    @Test fun skipsInvalidAndEmptyCues() {
        val source = "1\n00:00:02,000 --> 00:00:01,000\nSai\n\n2\n00:00:03,000 --> 00:00:04,000\nĐúng"
        val cues = Srt.parse(source)
        assertEquals(1, cues.size)
        assertEquals("Đúng", cues.first().text)
    }

    @Test fun serializeAndParseKeepsSubtitleText() {
        val original = listOf(SubtitleCue(1, "00:00:00,000", "00:00:02,000", "Dòng một\nDòng hai"))
        assertEquals(original.first().text, Srt.parse(Srt.serialize(original)).first().text)
    }

    @Test fun validationReportsBadTimeAndEmptyText() {
        val errors = Srt.validate(listOf(SubtitleCue(1, "00:00:02,000", "00:00:01,000", "")))
        assertTrue(errors.size >= 2)
    }

    @Test fun splitAndMergeKeepContinuousTimeline() {
        val original = listOf(SubtitleCue(1, "00:00:00,000", "00:00:04,000", "Một hai ba bốn"))
        val split = Srt.splitCue(original, 0)
        assertEquals(2, split.size)
        assertEquals(split[0].end, split[1].start)
        val merged = Srt.mergeWithPrevious(split, 1)
        assertEquals(1, merged.size)
        assertEquals("Một hai ba bốn", merged.first().text)
    }
}
