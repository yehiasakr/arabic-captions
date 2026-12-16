"""SRT/VTT parsing, timing, and splitting captions that are too long."""

import unittest

from satar.subtitles import (
    Cue,
    build_events,
    parse_srt,
    parse_subtitles,
    parse_timecode,
    parse_vtt,
    text_to_cues,
)

from .helpers import estimate_measurer

SRT = """1
00:00:01,000 --> 00:00:04,000
الاقتصاد المصري
تأثر بالحرب

2
00:00:04,500 --> 00:00:08,000
12.5% من عائدات قناة السويس اختفت
"""

VTT = """WEBVTT

NOTE this is a comment

00:00:01.000 --> 00:00:04.000 line:0 position:50%
الاقتصاد المصري تأثر بالحرب

cue-2
00:04.500 --> 00:08.000
12.5% من عائدات قناة السويس اختفت
"""


class TimecodeTests(unittest.TestCase):
    def test_srt_and_vtt_forms(self):
        self.assertAlmostEqual(parse_timecode("00:00:01,500"), 1.5)
        self.assertAlmostEqual(parse_timecode("00:00:01.500"), 1.5)
        self.assertAlmostEqual(parse_timecode("01:02.500"), 62.5)
        self.assertAlmostEqual(parse_timecode("1:02:03.250"), 3723.25)

    def test_garbage_is_rejected(self):
        with self.assertRaises(ValueError):
            parse_timecode("soon")


class SrtTests(unittest.TestCase):
    def test_parse(self):
        cues = parse_srt(SRT)
        self.assertEqual(len(cues), 2)
        self.assertAlmostEqual(cues[0].start, 1.0)
        self.assertAlmostEqual(cues[0].end, 4.0)
        self.assertEqual(cues[0].lines, ["الاقتصاد المصري", "تأثر بالحرب"])

    def test_bom_and_crlf(self):
        cues = parse_srt("\ufeff" + SRT.replace("\n", "\r\n"))
        self.assertEqual(len(cues), 2)

    def test_missing_index_line(self):
        cues = parse_srt("00:00:02,000 --> 00:00:03,000\nنص\n")
        self.assertEqual(len(cues), 1)
        self.assertAlmostEqual(cues[0].start, 2.0)

    def test_detection(self):
        self.assertEqual(len(parse_subtitles(SRT)), 2)


class VttTests(unittest.TestCase):
    def test_parse(self):
        cues = parse_vtt(VTT)
        self.assertEqual(len(cues), 2)
        self.assertAlmostEqual(cues[0].start, 1.0)
        self.assertAlmostEqual(cues[1].start, 4.5)
        self.assertEqual(cues[1].lines, ["12.5% من عائدات قناة السويس اختفت"])

    def test_detection(self):
        self.assertEqual(len(parse_subtitles(VTT)), 2)

    def test_plain_text_is_not_a_subtitle_file(self):
        with self.assertRaises(ValueError):
            parse_subtitles("مجرد نص عادي")


class TextToCueTests(unittest.TestCase):
    def setUp(self):
        self.measurer = estimate_measurer(64)
        self.max_width = 848.0
        self.text = (
            "في الشهر الأول من الحرب، فقد الاقتصاد المصري 12.5% من عائدات قناة السويس. "
            "الرقم يبدو صغيرًا لكنه يعادل 700 مليون دولار في 90 يومًا فقط. "
            "سألت ثلاثة تجار في العتبة: هل ارتفعت الأسعار فعلًا أم أن الناس تشعر بذلك؟"
        )

    def test_cues_cover_the_whole_duration_in_order(self):
        cues = text_to_cues(self.text, 20.0, self.measurer, self.max_width, max_lines=3)
        self.assertGreater(len(cues), 1)
        self.assertAlmostEqual(cues[0].start, 0.0)
        self.assertAlmostEqual(cues[-1].end, 20.0)
        for earlier, later in zip(cues, cues[1:]):
            self.assertAlmostEqual(earlier.end, later.start)

    def test_no_cue_is_shorter_than_the_minimum(self):
        cues = text_to_cues(
            self.text, 20.0, self.measurer, self.max_width, max_lines=3, min_duration=1.0
        )
        for cue in cues:
            self.assertGreaterEqual(cue.duration, 0.99, cue.text)

    def test_every_cue_fits_the_line_cap(self):
        cues = text_to_cues(self.text, 20.0, self.measurer, self.max_width, max_lines=2)
        for cue in cues:
            lines = build_events([cue], self.measurer, self.max_width, 2)
            for _start, _end, cue_lines in lines:
                self.assertLessEqual(len(cue_lines), 2, cue.text)

    def test_empty_text(self):
        self.assertEqual(text_to_cues("   ", 10.0, self.measurer, self.max_width), [])

    def test_zero_duration_is_rejected(self):
        with self.assertRaises(ValueError):
            text_to_cues(self.text, 0, self.measurer, self.max_width)


class BuildEventTests(unittest.TestCase):
    def setUp(self):
        self.measurer = estimate_measurer(64)
        self.max_width = 700.0

    def test_short_cue_keeps_its_timing(self):
        cue = Cue(1.0, 4.0, ["نص قصير"])
        events = build_events([cue], self.measurer, self.max_width, 2)
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0][0], 1.0)
        self.assertEqual(events[0][1], 4.0)

    def test_long_cue_is_split_with_contiguous_timing(self):
        long_text = (
            "في الشهر الأول من الحرب فقد الاقتصاد المصري نسبة كبيرة من عائدات قناة السويس "
            "وهذا الرقم يعادل سبعمئة مليون دولار في تسعين يومًا فقط لا غير"
        )
        cue = Cue(0.0, 12.0, [long_text])
        events = build_events([cue], self.measurer, self.max_width, 2)
        self.assertGreater(len(events), 1)
        self.assertAlmostEqual(events[0][0], 0.0)
        self.assertAlmostEqual(events[-1][1], 12.0)
        for earlier, later in zip(events, events[1:]):
            self.assertAlmostEqual(earlier[1], later[0])
        for _start, _end, lines in events:
            self.assertLessEqual(len(lines), 2)
            for line in lines:
                self.assertLessEqual(self.measurer.width(line), self.max_width + 0.5)

    def test_lines_never_overflow(self):
        cue = Cue(0.0, 5.0, ["كلمة " * 40])
        events = build_events([cue], self.measurer, self.max_width, 3)
        for _start, _end, lines in events:
            for line in lines:
                self.assertLessEqual(self.measurer.width(line), self.max_width + 0.5)


if __name__ == "__main__":
    unittest.main()
