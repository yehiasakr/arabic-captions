"""A caption font that cannot set Arabic must never be used silently.

This is the failure that turned CI red once: with a Latin-only font, the
measurer fell back to .notdef boxes while libass substituted a real Arabic
font at a size nobody could predict, so measured widths were 20% short.
"""

import unittest

from satar.fonts import ARABIC_SAMPLE, Face, FontError, load_face
from satar.widths import Measurer

from .helpers import estimate_measurer, have_arabic_font, system_face

LATIN_ONLY_CANDIDATES = ("DejaVu Serif", "Noto Sans Thai", "Noto Sans Hebrew", "Noto Serif")


def latin_only_face():
    for family in LATIN_ONLY_CANDIDATES:
        try:
            face = load_face(family, bold=True)
        except FontError:
            continue
        if not face.covers_arabic:
            return face
    return None


class CoverageFlagTests(unittest.TestCase):
    def test_arabic_font_covers_arabic(self):
        face = system_face()
        if face is None:
            self.skipTest("no Arabic-capable font on this machine")
        self.assertTrue(face.covers_arabic)

    def test_latin_only_font_does_not(self):
        face = latin_only_face()
        if face is None:
            self.skipTest("no Latin-only font on this machine")
        self.assertFalse(face.covers_arabic)
        self.assertTrue(face.missing(ARABIC_SAMPLE))

    def test_unknown_cmap_is_assumed_usable(self):
        self.assertTrue(Face("x", "x", 1000, 800, -200, set()).covers_arabic)


class SubstitutionTests(unittest.TestCase):
    def test_latin_only_primary_uses_the_fallback_chain_for_arabic(self):
        face = latin_only_face()
        if face is None:
            self.skipTest("no Latin-only font on this machine")
        measurer = Measurer(face, 64, backend="estimate")
        if not any(f.covers_arabic for f in measurer.fallbacks):
            self.skipTest("no Arabic face in the fallback chain")
        used = {f.family for _run, f in measurer._runs("تقرير")}
        self.assertNotIn(face.family, used)

    def test_characters_no_font_has_are_reported(self):
        latin_only = latin_only_face()
        if latin_only is None:
            self.skipTest("no Latin-only font on this machine")
        # an empty chain: nothing can cover the Arabic
        measurer = Measurer(latin_only, 64, fallback=[], backend="estimate")
        self.assertTrue(measurer.missing_glyphs("تقرير"))

    def test_empty_fallback_list_is_kept(self):
        measurer = Measurer(Face("x", "x", 1000, 800, -200, set()), 64, fallback=[], backend="estimate")
        self.assertEqual(measurer.fallbacks, [])

    def test_single_fallback_is_wrapped_in_a_chain(self):
        face = system_face() or Face("x", "x", 1000, 800, -200, set())
        measurer = Measurer(face, 64, fallback=face, backend="estimate")
        self.assertEqual(len(measurer.fallbacks), 1)


class CliGuardTests(unittest.TestCase):
    def test_cli_refuses_a_font_without_arabic(self):
        import contextlib
        import io

        from satar.cli import main

        face = latin_only_face()
        if face is None:
            self.skipTest("no Latin-only font on this machine")
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = main(["break", "نص عربي", "--font-file", face.path])
        self.assertEqual(code, 3)
        self.assertIn("no Arabic glyphs", err.getvalue())


if __name__ == "__main__":
    unittest.main()
