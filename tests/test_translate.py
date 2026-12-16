"""Translation: the timing stays, the lines are broken again.

The engine is stubbed here, so these run without argostranslate installed. One
test uses the real engine and skips when it is not there.
"""

import os
import tempfile
import unittest
from unittest import mock

from sutur import translate as tr
from sutur.subtitles import Cue, parse_srt

ARABIC = Cue(0.0, 7.18, ["في الشهر الأول من الحرب", "فقد الاقتصاد المصري"])
SHORT = Cue(7.18, 9.48, ["عائدات قناة السويس"])

LONG_ENGLISH = (
    "In the first month of the war the Egyptian economy lost twelve percent "
    "of the revenue of the Suez Canal"
)


class FakeMeasurer:
    def width(self, text):
        return len(text) * 10


def measurer_for(_text):
    return FakeMeasurer()


class TranslateCueTests(unittest.TestCase):
    def test_the_timing_does_not_move_and_the_lines_are_re_broken(self):
        with mock.patch.object(tr, "translate_text", return_value=LONG_ENGLISH):
            cues, texts, splits = tr.translate_cues(
                [ARABIC, SHORT], "ar", "en", measurer_for, 300, 2
            )
        # the span as a whole does not move, even when a cue is split
        self.assertAlmostEqual(cues[0].start, 0.0)
        self.assertAlmostEqual(cues[-1].end, 9.48)
        for cue in cues:
            self.assertGreater(cue.end, cue.start)
        for earlier, later in zip(cues, cues[1:]):
            self.assertAlmostEqual(earlier.end, later.start)
        self.assertIn(7.18, [round(cue.start, 2) for cue in cues] + [round(cue.end, 2) for cue in cues])
        # the English is longer than the Arabic was, so the break differs
        self.assertNotEqual(cues[0].lines, ARABIC.lines)
        self.assertGreater(len(cues[0].lines), 1)
        self.assertTrue(all(cue.text for cue in cues))
        self.assertEqual(len(texts), 2)
        self.assertGreaterEqual(splits, 0)

    def test_a_translation_too_long_for_the_frame_is_split_not_clipped(self):
        with mock.patch.object(tr, "translate_text", return_value=LONG_ENGLISH):
            cues, texts, splits = tr.translate_cues([ARABIC], "ar", "en", measurer_for, 120, 1)
        self.assertEqual(splits, 1)
        self.assertGreater(len(cues), 1)
        # every line is on screen somewhere, in order, and nothing is dropped
        joined = " ".join(" ".join(cue.lines) for cue in cues)
        self.assertEqual(joined, LONG_ENGLISH)
        # the span as a whole is the original's
        self.assertAlmostEqual(cues[0].start, ARABIC.start)
        self.assertAlmostEqual(cues[-1].end, ARABIC.end)
        for earlier, later in zip(cues, cues[1:]):
            self.assertAlmostEqual(earlier.end, later.start)
        # each cue respects the frame
        for cue in cues:
            self.assertLessEqual(len(cue.lines), 1)
        self.assertEqual(texts, [LONG_ENGLISH])

    def test_an_empty_cue_is_left_alone(self):
        empty = Cue(1.0, 2.0, [""])
        with mock.patch.object(tr, "translate_text") as engine:
            cues, _texts, _splits = tr.translate_cues([empty], "ar", "en", measurer_for, 300, 2)
        engine.assert_not_called()
        self.assertEqual(cues[0].start, 1.0)

    def test_same_language_is_a_no_op(self):
        self.assertEqual(tr.translate_text("مرحبا", "ar", "ar"), "مرحبا")


class MissingEngineTests(unittest.TestCase):
    def test_the_error_names_the_install_command(self):
        with mock.patch.dict("sys.modules", {"argostranslate": None}):
            self.assertFalse(tr.have_engine())
            with self.assertRaises(tr.TranslateError) as caught:
                tr.ensure_pair("ar", "en")
        self.assertIn(tr.INSTALL_HINT, str(caught.exception))
        self.assertNotIn("Traceback", str(caught.exception))

    def test_no_download_refuses_instead_of_fetching(self):
        with mock.patch.object(tr, "have_engine", return_value=True):
            with mock.patch.object(tr, "_engine", return_value=(mock.Mock(get_installed_packages=lambda: []), mock.Mock())):
                with self.assertRaises(tr.TranslateError) as caught:
                    tr.ensure_pair("ar", "en", allow_download=False)
        self.assertIn("no translation path", str(caught.exception))


class CliTests(unittest.TestCase):
    def test_missing_engine_exits_with_the_install_command(self):
        from sutur import cli

        with tempfile.TemporaryDirectory() as folder:
            source = os.path.join(folder, "in.srt")
            with open(source, "w", encoding="utf-8") as handle:
                handle.write(
                    "1\n00:00:00,000 --> 00:00:07,180\nفي الشهر الأول من الحرب\n"
                )
            out = os.path.join(folder, "out.srt")
            with mock.patch.object(
                cli, "ensure_pair", side_effect=tr.TranslateError(tr.INSTALL_HINT)
            ):
                with mock.patch("sys.stderr") as stderr:
                    code = cli.main(["translate", source, "--to", "en", "-o", out])
                    written = "".join(call.args[0] for call in stderr.write.call_args_list)
        self.assertEqual(code, 5)
        self.assertIn("pip install", written)

    def test_a_real_translation_keeps_the_timings(self):
        if not tr.have_engine() or ("ar", "en") not in tr.installed_pairs():
            self.skipTest("install argostranslate and the ar-en package to run this")
        from sutur import cli

        with tempfile.TemporaryDirectory() as folder:
            source = os.path.join(folder, "in.srt")
            with open(source, "w", encoding="utf-8") as handle:
                handle.write(
                    "1\n00:00:00,000 --> 00:00:07,180\n"
                    "في الشهر الأول من الحرب، فقد الاقتصاد المصري اثني عشر بالمئة\n"
                )
            out = os.path.join(folder, "out.srt")
            code = cli.main(["translate", source, "--to", "en", "-o", out])
            self.assertEqual(code, 0)
            with open(out, encoding="utf-8") as handle:
                translated = parse_srt(handle.read())
        self.assertEqual(len(translated), 1)
        self.assertAlmostEqual(translated[0].start, 0.0)
        self.assertAlmostEqual(translated[0].end, 7.18)
        self.assertRegex(translated[0].text, "[A-Za-z]")


if __name__ == "__main__":
    unittest.main()
