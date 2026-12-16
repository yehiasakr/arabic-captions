"""ASS output: the parts libass needs to shape and place Arabic correctly."""

import os
import tempfile
import unittest

from satar.ass import ALIGN, AssDocument, Style, ass_time, colour, escape_text


class TimeTests(unittest.TestCase):
    def test_format(self):
        self.assertEqual(ass_time(0), "0:00:00.00")
        self.assertEqual(ass_time(1.5), "0:00:01.50")
        self.assertEqual(ass_time(3661.239), "1:01:01.24")
        self.assertEqual(ass_time(-3), "0:00:00.00")


class ColourTests(unittest.TestCase):
    def test_hex_to_ass_bgr(self):
        self.assertEqual(colour("#FF0000"), "&H000000FF")
        self.assertEqual(colour("#00FF00"), "&H0000FF00")
        self.assertEqual(colour("#FFFFFF"), "&H00FFFFFF")

    def test_named(self):
        self.assertEqual(colour("white"), "&H00FFFFFF")

    def test_bad_value(self):
        with self.assertRaises(ValueError):
            colour("#FFF")


class EscapeTests(unittest.TestCase):
    def test_braces_are_escaped(self):
        self.assertEqual(escape_text("{tag}"), "\\{tag\\}")

    def test_plain_arabic_is_untouched(self):
        text = "الاقتصاد 12.5% — «تقرير»"
        self.assertEqual(escape_text(text), text)


class DocumentTests(unittest.TestCase):
    def setUp(self):
        self.style = Style(font_name="Noto Sans Arabic", font_size=135, margin_l=96, margin_r=144, margin_v=380)
        self.doc = AssDocument(width=1080, height=1920, style=self.style)

    def test_script_info_keeps_our_line_breaks(self):
        rendered = self.doc.render()
        self.assertIn("WrapStyle: 2", rendered)
        self.assertIn("PlayResX: 1080", rendered)
        self.assertIn("PlayResY: 1920", rendered)
        self.assertIn("ScaledBorderAndShadow: yes", rendered)

    def test_style_line_has_every_field(self):
        line = self.style.render()
        self.assertTrue(line.startswith("Style: "))
        self.assertEqual(len(line.split(",")), 23)
        self.assertIn("Noto Sans Arabic", line)

    def test_lines_are_joined_with_hard_breaks(self):
        self.doc.add_lines(0, 2, ["السطر الأول", "السطر الثاني"])
        event = self.doc.events[0]
        self.assertIn("السطر الأول\\Nالسطر الثاني", event)
        self.assertTrue(event.startswith("Dialogue: 0,0:00:00.00,0:00:02.00,Caption,"))

    def test_empty_caption_is_skipped(self):
        self.doc.add_lines(0, 2, [])
        self.assertEqual(self.doc.events, [])

    def test_write_uses_utf8(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "out.ass")
            self.doc.add_text(0, 1, "نص عربي")
            self.doc.write(path)
            with open(path, encoding="utf-8") as handle:
                content = handle.read()
        self.assertIn("نص عربي", content)
        self.assertTrue(content.endswith("\n"))

    def test_alignment_codes(self):
        self.assertEqual(ALIGN["bottom-center"], 2)
        self.assertEqual(ALIGN["bottom-right"], 3)
        self.assertEqual(ALIGN["top-center"], 8)


if __name__ == "__main__":
    unittest.main()
