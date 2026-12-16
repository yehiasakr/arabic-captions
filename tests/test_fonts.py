"""Font lookup and the metrics libass uses to size glyphs."""

import os
import unittest
from unittest import mock

from satar import fonts as fonts_module
from satar.fonts import (
    ARABIC_SAMPLE,
    Face,
    FontError,
    load_default_face,
    load_face,
    resolve_font,
)

from .helpers import have_arabic_font, system_face


class MetricsTests(unittest.TestCase):
    @unittest.skipUnless(have_arabic_font(), "no font file on this machine")
    def test_scale_is_em_over_ascender_descender(self):
        face = system_face()
        expected = face.units_per_em / (face.ascender - face.descender)
        self.assertAlmostEqual(face.scale, expected)
        self.assertGreater(face.scale, 0.2)
        self.assertLess(face.scale, 1.2)

    def test_em_px_matches_the_scale(self):
        face = Face("x", "x", 1000, 800, -200, set())
        self.assertAlmostEqual(face.scale, 1.0)
        self.assertAlmostEqual(face.em_px(64), 64.0)

    def test_noto_sans_arabic_is_about_0_47(self):
        try:
            face = load_face("Noto Sans Arabic", bold=True)
        except FontError:
            self.skipTest("Noto Sans Arabic is not installed")
        # 1000 units per em against a 2112-unit ascender/descender box
        self.assertAlmostEqual(face.scale, 0.4735, places=3)

    def test_broken_metrics_do_not_crash(self):
        face = Face("x", "x", 1000, 0, 0, set())
        self.assertEqual(face.scale, 1.0)


class CoverageTests(unittest.TestCase):
    @unittest.skipUnless(have_arabic_font(), "no font file on this machine")
    def test_arabic_letters_are_covered(self):
        face = system_face()
        if not face.codepoints:
            self.skipTest("font has no readable cmap")
        self.assertEqual(face.missing("اقتصاد"), [])

    @unittest.skipUnless(have_arabic_font(), "no font file on this machine")
    def test_missing_glyphs_are_reported(self):
        face = system_face()
        if not face.codepoints:
            self.skipTest("font has no readable cmap")
        missing = face.missing("اقتصاد ☃")
        self.assertEqual(missing, ["☃"])

    def test_face_without_cmap_claims_coverage(self):
        face = Face("x", "x", 1000, 800, -200, set())
        self.assertEqual(face.missing("anything"), [])


def fake_face(family: str, extra: str = "") -> Face:
    """A face with the Arabic sample plus whatever ``extra`` characters."""
    chars = set(ARABIC_SAMPLE) | set("أإآئؤةى 0123456789.,%") | set(extra)
    return Face(
        path="/nonexistent/%s.ttf" % family,
        family=family,
        units_per_em=1000,
        ascender=800,
        descender=-200,
        codepoints={ord(char) for char in chars},
    )


class FontChoiceTests(unittest.TestCase):
    """Pick the face that borrows the fewest glyphs for the whole file.

    0.1.6 required a face to cover every character, so one emoji line sent a
    320-cue file from IBM Plex Sans Arabic to Noto Sans Arabic, which has no
    Latin, and every Latin run in the file became a borrowed glyph at twice
    the caption size.
    """

    ARABIC = "في الشهر الأول من الحرب فقد الاقتصاد المصري عائدات قناة السويس."
    URL = "التقرير على https://example.com/report-2026"
    EMOJI = "سطر فيه إيموجي 😀"

    def choose(self, faces, text):
        def fake_load(name, bold=False):
            if name in faces:
                return faces[name]
            raise FontError("not installed: %s" % name)

        with mock.patch.object(fonts_module, "load_face", side_effect=fake_load), \
                mock.patch.object(fonts_module, "list_arabic_fonts", return_value=[]):
            return load_default_face(bold=True, text=text)

    def test_one_emoji_keeps_the_face_that_covers_latin(self):
        plex = fake_face("IBM Plex Sans Arabic", "abcdehiklmnoprstux/:-.")
        noto = fake_face("Noto Sans Arabic")
        text = "\n".join([self.ARABIC, self.URL] * 10 + [self.EMOJI])
        chosen = self.choose({"IBM Plex Sans Arabic": plex, "Noto Sans Arabic": noto}, text)
        self.assertEqual(chosen.family, "IBM Plex Sans Arabic")
        # The emoji is the only thing it borrows; the URL is set in the caption
        # face, at the caption size.
        self.assertEqual(chosen.missing(text), ["😀"])

    def test_a_tie_goes_to_the_earlier_family(self):
        cairo = fake_face("Cairo", "abc")
        plex = fake_face("IBM Plex Sans Arabic", "abc")
        chosen = self.choose(
            {"Cairo": cairo, "IBM Plex Sans Arabic": plex}, self.ARABIC + " abc 😀"
        )
        self.assertEqual(chosen.family, "Cairo")

    def test_a_general_face_is_only_used_when_no_arabic_face_is_installed(self):
        dejavu = fake_face("DejaVu Sans", "abcdefghijklmnopqrstuvwxyz:/.-0123456789")
        chosen = self.choose({"DejaVu Sans": dejavu}, self.ARABIC + " " + self.URL)
        self.assertEqual(chosen.family, "DejaVu Sans")

    def test_a_face_without_arabic_is_never_chosen(self):
        latin = Face("/nonexistent/Latin.ttf", "Latin Sans", 1000, 800, -200,
                     {ord(c) for c in "abcdefghijklmnopqrstuvwxyz"})
        noto = fake_face("Noto Sans Arabic")
        chosen = self.choose({"Liberation Sans": latin, "Noto Sans Arabic": noto},
                             self.ARABIC + " abc")
        self.assertEqual(chosen.family, "Noto Sans Arabic")

    def test_no_text_takes_the_first_candidate(self):
        cairo = fake_face("Cairo")
        noto = fake_face("Noto Sans Arabic")
        chosen = self.choose({"Cairo": cairo, "Noto Sans Arabic": noto}, "")
        self.assertEqual(chosen.family, "Cairo")


class LookupTests(unittest.TestCase):
    def test_a_path_is_used_as_is(self):
        face = system_face()
        if face is None:
            self.skipTest("no font file on this machine")
        self.assertEqual(resolve_font(face.path), face.path)

    def test_unknown_family_names_the_options(self):
        with self.assertRaises(FontError) as caught:
            resolve_font("No Such Font Family 12345")
        self.assertIn("satar fonts", str(caught.exception))

    def test_missing_path_is_reported(self):
        with self.assertRaises(FontError):
            resolve_font("/nope/not-a-font.ttf")

    def test_family_name_resolves_to_a_file(self):
        face = system_face()
        if face is None:
            self.skipTest("no font file on this machine")
        path = resolve_font(face.family)
        self.assertTrue(os.path.exists(path))


if __name__ == "__main__":
    unittest.main()
