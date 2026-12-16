"""Inline markup in SRT/VTT files is dropped, not printed."""

import unittest

from satar.subtitles import parse_srt


class MarkupTests(unittest.TestCase):
    def test_html_tags_are_removed(self):
        srt = "1\n00:00:01,000 --> 00:00:02,000\n<i>الاقتصاد</i> <b>تعب</b>\n"
        cues = parse_srt(srt)
        self.assertEqual(cues[0].lines, ["الاقتصاد تعب"])

    def test_ass_position_tags_are_removed(self):
        srt = "1\n00:00:01,000 --> 00:00:02,000\n{\\an8}نص في الأعلى\n"
        cues = parse_srt(srt)
        self.assertEqual(cues[0].lines, ["نص في الأعلى"])

    def test_entities_are_decoded(self):
        srt = "1\n00:00:01,000 --> 00:00:02,000\nR&amp;D في القاهرة\n"
        cues = parse_srt(srt)
        self.assertEqual(cues[0].lines, ["R&D في القاهرة"])


if __name__ == "__main__":
    unittest.main()
