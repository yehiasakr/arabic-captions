"""The command line, end to end, without ffmpeg."""

import contextlib
import io
import json
import os
import tempfile
import unittest

from sutur.cli import main

from .helpers import have_arabic_font

TEXT = (
    "في الشهر الأول من الحرب، فقد الاقتصاد المصري 12.5% من عائدات قناة السويس. "
    "الرقم يبدو صغيرًا لكنه يعادل 700 مليون دولار في 90 يومًا فقط."
)


def run(argv):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = main(argv)
    return code, out.getvalue(), err.getvalue()


@unittest.skipUnless(have_arabic_font(), "needs an Arabic font to measure with")
class CliTests(unittest.TestCase):
    def test_break_prints_lines_that_fit(self):
        code, out, _err = run(["break", TEXT, "--preset", "reels"])
        self.assertEqual(code, 0)
        self.assertIn("px", out)
        self.assertGreater(len(out.strip().splitlines()), 2)

    def test_break_json(self):
        code, out, _err = run(["break", TEXT, "--size", "1080x1920", "--json"])
        self.assertEqual(code, 0)
        payload = json.loads(out)
        self.assertEqual(payload["frame"], [1080, 1920])
        self.assertLessEqual(payload["max_width"], 1080)
        for line in payload["lines"]:
            self.assertLessEqual(line["width"], payload["max_width"] + 1)

    def test_build_writes_an_ass_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = os.path.join(tmp, "script.txt")
            with open(source, "w", encoding="utf-8") as handle:
                handle.write(TEXT)
            target = os.path.join(tmp, "out.ass")
            code, out, _err = run(
                ["build", source, "-o", target, "--preset", "reels", "--duration", "12"]
            )
            self.assertEqual(code, 0)
            self.assertTrue(os.path.exists(target))
            with open(target, encoding="utf-8") as handle:
                content = handle.read()
        self.assertIn("WrapStyle: 2", content)
        self.assertIn("PlayResY: 1920", content)
        self.assertIn("Dialogue:", content)
        self.assertIn("\\N", content)

    def test_build_without_duration_for_plain_text_fails_clearly(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = os.path.join(tmp, "script.txt")
            with open(source, "w", encoding="utf-8") as handle:
                handle.write(TEXT)
            code, _out, err = run(["build", source, "-o", os.path.join(tmp, "x.ass")])
        self.assertEqual(code, 2)
        self.assertIn("--duration", err)

    def test_build_from_srt(self):
        srt = "1\n00:00:01,000 --> 00:00:03,000\n" + TEXT + "\n"
        with tempfile.TemporaryDirectory() as tmp:
            source = os.path.join(tmp, "in.srt")
            with open(source, "w", encoding="utf-8") as handle:
                handle.write(srt)
            target = os.path.join(tmp, "out.ass")
            code, _out, _err = run(["build", source, "-o", target, "--preset", "feed"])
            self.assertEqual(code, 0)
            with open(target, encoding="utf-8") as handle:
                content = handle.read()
        self.assertIn("PlayResY: 1350", content)

    def test_malformed_srt_stops_with_the_cue_number(self):
        srt = (
            "1\n00:00:xx,000 --> 00:00:02,000\n" + TEXT + "\n\n"
            "2\n00:00:03,000 --> 00:00:05,000\n" + TEXT + "\n"
        )
        with tempfile.TemporaryDirectory() as tmp:
            source = os.path.join(tmp, "bad.srt")
            with open(source, "w", encoding="utf-8") as handle:
                handle.write(srt)
            target = os.path.join(tmp, "out.ass")
            code, _out, err = run(["build", source, "-o", target])
            self.assertFalse(os.path.exists(target))
        self.assertEqual(code, 2)
        self.assertIn("cue 1", err)
        self.assertIn("00:00:xx,000", err)

    def test_presets_command(self):
        code, out, _err = run(["presets"])
        self.assertEqual(code, 0)
        for name in ("reels", "feed", "square", "wide"):
            self.assertIn(name, out)

    def test_font_size_override(self):
        code, out, _err = run(["break", TEXT, "--preset", "reels", "--font-size", "90", "--json"])
        self.assertEqual(code, 0)
        payload = json.loads(out)
        self.assertEqual(payload["em_px"], 90)
        self.assertGreater(payload["measurer"]["ass_font_size"], 90)

    def test_missing_input_file(self):
        code, _out, err = run(["build", "/nope/missing.txt", "-o", "/tmp/x.ass", "--duration", "5"])
        self.assertEqual(code, 2)
        self.assertIn("no such file", err)

    def test_empty_script_says_it_is_empty(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = os.path.join(tmp, "empty.txt")
            with open(source, "w", encoding="utf-8") as handle:
                handle.write("   \n\n")
            code, _out, err = run(["build", source, "-o", os.path.join(tmp, "x.ass")])
        self.assertEqual(code, 2)
        self.assertIn("empty", err)
        # Not the --duration message: that one is about plain text, and this
        # file has no text in it at all.
        self.assertNotIn("--duration", err)



if __name__ == "__main__":
    unittest.main()
