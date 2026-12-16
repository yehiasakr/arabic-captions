"""The substitution warning should be useful, not noise.

Noto Sans Arabic has no `%`, so a percentage in a caption is substituted
from another font. At caption size that is invisible, and warning about it
on every run would train people to ignore the warning. A substituted Latin
word is worth saying out loud.
"""

import contextlib
import io
import unittest

from satar.cli import _cue_units, _report_font, main
from satar.fonts import ARABIC_SAMPLE, Face
from satar.subtitles import Cue
from satar.widths import Measurer

from .helpers import have_arabic_font


def run(argv):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = main(argv)
    return code, out.getvalue(), err.getvalue()


@unittest.skipUnless(have_arabic_font(), "needs an Arabic font to measure with")
class WarningTests(unittest.TestCase):
    def test_punctuation_only_substitution_is_quiet(self):
        code, _out, err = run(["break", "ارتفع 12.5% فقط.", "--preset", "reels"])
        self.assertEqual(code, 0)
        self.assertNotIn("no glyph", err)

    def test_substituted_letters_are_reported(self):
        code, _out, err = run(["break", "تقرير BNP Paribas عن 2026", "--preset", "reels"])
        self.assertEqual(code, 0)
        if "no glyph" not in err:
            self.skipTest("the resolved font covers Latin")
        self.assertIn("B N P", err.replace("'", ""))


def arabic_only_measurer() -> Measurer:
    """A measurer whose face sets Arabic and nothing else, like Noto Sans Arabic."""
    face = Face(
        path="/nonexistent/arabic-only.ttf",
        family="Arabic Only",
        units_per_em=1000,
        ascender=800,
        descender=-200,
        codepoints={ord(char) for char in ARABIC_SAMPLE + "أإآئؤةى0123456789"},
    )
    return Measurer(face, 64, backend="estimate")


class PerCueReportingTests(unittest.TestCase):
    """The warning names the caption that comes out in a borrowed glyph.

    0.1.6 printed one line for the whole file, so on a 320-cue file the warning
    said that something somewhere was substituted and named no cue at all.
    """

    def report(self, cues):
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            borrowed = _report_font(arabic_only_measurer(), _cue_units(cues))
        return borrowed, err.getvalue()

    def test_only_the_cue_that_borrows_a_glyph_is_named(self):
        cues = [
            Cue(1.0, 2.0, ["نص عربي"]),
            Cue(2.0, 3.0, ["تقرير BNP"]),
            Cue(3.0, 4.0, ["نص عربي آخر"]),
        ]
        borrowed, err = self.report(cues)
        self.assertIn("cue 2 at 0:00:02.00", err)
        self.assertNotIn("cue 1 at", err)
        self.assertNotIn("cue 3 at", err)
        self.assertEqual([entry["cue"] for entry in borrowed], [2])
        self.assertEqual(borrowed[0]["characters"], ["B", "N", "P"])

    def test_the_report_says_how_many_cues_are_affected(self):
        cues = [Cue(1.0, 2.0, ["نص"]), Cue(2.0, 3.0, ["ABC"])]
        _borrowed, err = self.report(cues)
        self.assertIn("1 of 2 cue(s)", err)

    def test_an_emoji_counts_as_a_borrowed_glyph(self):
        cues = [Cue(1.0, 2.0, ["سطر فيه 😀"])]
        borrowed, _err = self.report(cues)
        self.assertEqual(borrowed[0]["characters"], ["😀"])

    def test_a_percent_sign_alone_stays_quiet(self):
        cues = [Cue(1.0, 2.0, ["ارتفع 12.5% فقط"])]
        borrowed, err = self.report(cues)
        self.assertEqual(borrowed, [])
        self.assertNotIn("borrows", err)


if __name__ == "__main__":
    unittest.main()
