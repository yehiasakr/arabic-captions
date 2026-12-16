"""The four Latin languages the owner asked for, and the two others the same
bug reached.

The bug this file pins down: 0.1.7 and 2.0.0 glued every run of Latin letters
into one token, so a caption written in a Latin script was one unbreakable
token and the oversized-token path cut it in half. "Die Geschwindigkeitsbegr"
/ "enzung" is what a German caption looked like. The rule belongs only to a
caption whose own script is right to left, where a Latin run is an embedded
foreign name.

Each language is checked for the rules that are specific to it: German
compounds and umlauts, French punctuation spacing and the apostrophe, Spanish
openers and the eñe, English URLs and quoted phrases. Every check that can be
made on pixels is made on pixels.
"""

import os
import shutil
import subprocess
import tempfile
import unittest

from sutur.ass import AssDocument, Style
from sutur.breaks import (
    NO_LINE_START,
    glues_latin_phrases,
    normalize,
    tokenize,
    wrap_report,
)
from sutur.burn import escape_filter_path
from sutur.fonts import FontError
from sutur.presets import PRESETS
from sutur.scripts import caption_script
from sutur.subtitles import Cue, build_scripted_events
from sutur.widths import MeasurerChooser, have_exact_backend

from .helpers import have_ffmpeg

try:
    from PIL import Image
except Exception:  # pragma: no cover
    Image = None

PRESET = PRESETS["reels"]
MAX_WIDTH = PRESET.max_text_width
EM = PRESET.em_px

#: One long caption per language, at the reels frame, plus the characters the
#: owner named for each.
CASES = {
    "German": {
        "text": (
            "Die Geschwindigkeitsbegrenzung auf der Autobahn wurde wegen einer "
            "Rechtsschutzversicherung und großer Schäden verschärft."
        ),
        "chars": "äöüßÄÖÜ",
        "compounds": ("Geschwindigkeitsbegrenzung", "Rechtsschutzversicherung"),
    },
    "French": {
        "text": (
            "L'économie française a changé\u202f: la croissance reste faible\u202f! "
            "Le ministre a dit\u202f: «\u202fnous allons agir\u202f»."
        ),
        "chars": "éèàçœÉÈÀÇŒ«»\u202f",
        "compounds": (),
    },
    "Spanish": {
        "text": (
            "¿Cómo estás? ¡Es increíble que el año pasado no hubiera ni un solo "
            "día de lluvia en la región!"
        ),
        "chars": "ñ¿¡Ñ",
        "compounds": (),
    },
    "English": {
        "text": (
            "The full report is at https://example.com/reports/2026/economic-outlook "
            'and the minister said "we will not raise taxes this year".'
        ),
        "chars": "\"'“”",
        "compounds": (),
    },
}

#: Scripts the same bug reached, beyond the four the owner named.
OTHER_CASES = {
    "Cyrillic": "Привет мир, это по-русски, и это довольно длинная строка для кадра",
    "Greek": "Καλημέρα κόσμε, αυτό είναι ελληνικά, και είναι μια αρκετά μεγάλη γραμμή",
}


def chooser(**kwargs):
    return MeasurerChooser(EM, bold=True, **kwargs)


def face_or_skip(text):
    try:
        face = chooser().face_for(text)
    except FontError:
        raise unittest.SkipTest("no font for %s on this machine" % caption_script(text))
    return face


def missing_letters(face, text):
    """Glyphs a face lacks that anyone would notice.

    ASCII punctuation is left out: Noto Sans Hebrew has no ASCII comma, and a
    comma borrowed from another face is invisible at caption size.
    """
    return [char for char in face.missing(text) if not char.isascii()]


def wrap(text, max_width=MAX_WIDTH):
    measurer = chooser().measurer_for(text)
    return wrap_report(text, measurer, max_width), measurer


class WordBreakingTests(unittest.TestCase):
    """The bug itself: a Latin-script caption is not one giant token."""

    def test_a_latin_sentence_is_more_than_one_token(self):
        for language, case in CASES.items():
            with self.subTest(language):
                tokens = tokenize(case["text"])
                self.assertGreater(len(tokens), 5, tokens)

    def test_a_latin_name_stays_whole_inside_an_arabic_caption(self):
        # the rule the glue exists for, and the test in test_breaks that has
        # held it since 0.1.6: tests/test_breaks.py::LatinPhraseTests::
        # test_a_latin_name_is_not_split_across_lines
        text = "تقارير BNP Paribas تتوقع تعافيًا في الربع الثالث من 2026"
        self.assertTrue(glues_latin_phrases(text))
        self.assertIn("BNP Paribas", tokenize(text))
        result, _measurer = wrap(text)
        self.assertIn("BNP Paribas", " ".join(result.lines))
        for line in result.lines:
            self.assertNotEqual(line.strip(), "BNP", line)
            self.assertFalse(line.startswith("Paribas"), line)

    def test_a_latin_name_stays_whole_inside_a_hebrew_caption(self):
        text = "הדוח של BNP Paribas צופה התאוששות ברבעון השלישי של 2026"
        if missing_letters(face_or_skip(text), text):
            self.skipTest("no installed face covers this line")
        self.assertTrue(glues_latin_phrases(text))
        self.assertIn("BNP Paribas", tokenize(text))
        result, _measurer = wrap(text)
        self.assertIn("BNP Paribas", " ".join(result.lines))

    def test_words_are_never_cut_in_the_other_scripts(self):
        for language, text in OTHER_CASES.items():
            with self.subTest(language):
                if missing_letters(face_or_skip(text), text):
                    self.skipTest("no installed face covers %s" % language)
                result, _measurer = wrap(text)
                self.assertEqual(result.broken_words, [], language)
                self.assertEqual(" ".join(result.lines), normalize(text), language)


class GermanTests(unittest.TestCase):
    def test_the_long_compounds_break_without_overflow_or_an_orphan(self):
        case = CASES["German"]
        if face_or_skip(case["text"]).missing(case["text"]):
            self.skipTest("no installed face covers the German line")
        result, measurer = wrap(case["text"])
        # only the compounds are cut, every other word is whole. Whether a
        # compound has to be cut depends on the width model - the estimate
        # backend measures narrower than the real font - so the cut is forced
        # separately below.
        for broken in result.broken_words:
            self.assertIn(broken, case["compounds"], broken)
        for line in result.lines:
            self.assertLessEqual(measurer.width(line), MAX_WIDTH + 0.5, line)
            self.assertGreaterEqual(len(line.strip()), 2, "orphan line: %r" % line)
        joined = " ".join(result.lines)
        for word in ("Autobahn", "wurde", "wegen", "Schäden", "verschärft"):
            self.assertIn(word, joined, word)

    def test_a_forced_compound_split_never_leaves_one_character(self):
        # at a narrow frame the compound cannot fit whatever the width model
        text = "Geschwindigkeitsbegrenzung"
        if face_or_skip(text).missing(text):
            self.skipTest("no installed face covers the German line")
        result, measurer = wrap(text, max_width=400)
        self.assertGreater(len(result.lines), 2)
        for line in result.lines:
            self.assertGreaterEqual(len(line), 2, "orphan line: %r" % line)
            self.assertLessEqual(measurer.width(line), 400.5, line)
        self.assertEqual("".join(result.lines), text)

    def test_umlauts_and_sharp_s_survive_the_wrap(self):
        text = "Größe, Straße, Müll, Öl: die Prüfung der Überweisung ist überfällig."
        if face_or_skip(text).missing(text):
            self.skipTest("no installed face covers the German line")
        result, _measurer = wrap(text)
        self.assertEqual(" ".join(result.lines), normalize(text))
        for char in "äöüß":
            self.assertIn(char, " ".join(result.lines))


class FrenchTests(unittest.TestCase):
    def test_no_break_before_a_high_punctuation_mark(self):
        case = CASES["French"]
        if face_or_skip(case["text"]).missing(case["text"]):
            self.skipTest("no installed face covers the French line")
        result, _measurer = wrap(case["text"])
        for line in result.lines:
            self.assertNotIn(line[-1], "!?:;»", "line ends with punctuation: %r" % line)
            self.assertNotIn(line[0], "»", "line starts with a closing mark: %r" % line)

    def test_the_guillemet_pair_stays_together(self):
        text = "Le ministre a dit\u202f: «\u202fnous allons agir ensemble\u202f» et il est parti."
        if face_or_skip(text).missing(text):
            self.skipTest("no installed face covers the French line")
        result, measurer = wrap(text, max_width=measurer_width("Le ministre a dit"))
        joined = " ".join(result.lines)
        self.assertIn("«\u202fnous", joined)
        self.assertIn("ensemble\u202f»", joined)
        for line in result.lines:
            self.assertNotIn(line[0], "»", line)
            self.assertNotEqual(line[-1], "«", line)

    def test_the_apostrophe_never_starts_a_line(self):
        text = "l'économie de la France n'est pas l'économie de l'Europe, c'est autre chose."
        if face_or_skip(text).missing(text):
            self.skipTest("no installed face covers the French line")
        result, _measurer = wrap(text)
        joined = " ".join(result.lines)
        self.assertIn("l'économie", joined)
        for line in result.lines:
            self.assertNotEqual(line[0], "'", line)
            self.assertNotEqual(line[0], "’", line)

    def test_the_narrow_no_break_space_is_kept(self):
        text = "Pourquoi\u202f? Parce que\u202f: l'inflation."
        if face_or_skip(text).missing(text):
            self.skipTest("no installed face covers the French line")
        result, _measurer = wrap(text)
        self.assertEqual(" ".join(result.lines), normalize(text))
        self.assertIn("\u202f?", " ".join(result.lines))
        self.assertIn("\u202f:", " ".join(result.lines))


def measurer_width(text):
    return chooser().measurer_for(text).width(text)


class SpanishTests(unittest.TestCase):
    def test_an_opener_never_ends_a_line(self):
        case = CASES["Spanish"]
        if face_or_skip(case["text"]).missing(case["text"]):
            self.skipTest("no installed face covers the Spanish line")
        result, _measurer = wrap(case["text"])
        for line in result.lines:
            self.assertNotIn(line[-1], "¿¡", "line ends with an opener: %r" % line)
        # and the mark is still attached to its word
        joined = " ".join(result.lines)
        self.assertIn("¿Cómo", joined)
        self.assertIn("¡Es", joined)

    def test_an_opener_survives_a_space_after_it(self):
        # some writers do put a space after ¿; the break still may not fall there
        text = "El niño preguntó ¿ qué pasa ? y nadie contestó ¡ nada !"
        if face_or_skip(text).missing(text):
            self.skipTest("no installed face covers the Spanish line")
        tokens = tokenize(text)
        for token in tokens:
            self.assertNotEqual(token.strip(), "¿")
            self.assertNotEqual(token.strip(), "¡")
        result, _measurer = wrap(text, max_width=measurer_width("El niño preguntó"))
        for line in result.lines:
            self.assertNotIn(line[-1], "¿¡", line)

    def test_the_ene_is_kept(self):
        text = "El niño pequeño de España preguntó por el año."
        if face_or_skip(text).missing(text):
            self.skipTest("no installed face covers the Spanish line")
        result, _measurer = wrap(text)
        self.assertIn("niño", " ".join(result.lines))
        self.assertIn("España", " ".join(result.lines))


class EnglishTests(unittest.TestCase):
    def test_a_url_breaks_at_its_own_punctuation(self):
        case = CASES["English"]
        if face_or_skip(case["text"]).missing(case["text"]):
            self.skipTest("no installed face covers the English line")
        result, measurer = wrap(case["text"])
        for line in result.lines:
            self.assertLessEqual(measurer.width(line) + 0.5, MAX_WIDTH, line)
        url_lines = [line for line in result.lines if "example.com" in line or "reports/2026" in line]
        self.assertTrue(url_lines, result.lines)
        for line in url_lines:
            if line.endswith("outlook"):
                continue
            self.assertIn(line[-1], "/-._", "a URL was cut mid-word: %r" % line)

    def test_a_quoted_phrase_keeps_its_words(self):
        text = 'She said "we will not raise taxes this year" and left the room.'
        if face_or_skip(text).missing(text):
            self.skipTest("no installed face covers the English line")
        result, _measurer = wrap(text)
        joined = " ".join(result.lines)
        for word in ("raise", "taxes", "year"):
            self.assertIn(word, joined)
        self.assertEqual(result.broken_words, [])


class FaceTests(unittest.TestCase):
    """Every language has to come out on a face that can draw it."""

    def test_the_face_covers_each_language(self):
        for language, case in CASES.items():
            with self.subTest(language):
                face = face_or_skip(case["text"])
                self.assertEqual(face.missing(case["chars"]), [], face.family)
                self.assertEqual(
                    [char for char in face.missing(case["text"]) if not char.isascii()],
                    [],
                    face.family,
                )

    def test_a_language_whose_characters_the_default_face_lacks_gets_another(self):
        # the tiered rule has to move rather than draw a box
        text = "Größe, Straße, Öl: äöüß é è à ç œ ñ ¿ ¡"
        face = face_or_skip(text)
        self.assertEqual(face.missing(text), [], face.family)


# --------------------------------------------------------------------------
# what libass draws
# --------------------------------------------------------------------------


def render_lines(lines, em_px=EM, width=1200, height=400):
    """Render these caption lines with the face sutur chose, into a grey image."""
    text = " ".join(lines)
    face = face_or_skip(text)
    measurer = chooser().measurer_for_face(face)
    style = Style(
        font_name=face.family,
        font_size=measurer.ass_font_size,
        bold=True,
        outline=0,
        shadow=0,
        alignment=7,
        margin_l=0,
        margin_r=0,
        margin_v=0,
    )
    document = AssDocument(width=width, height=height, style=style)
    document.add_lines(0, 5, lines, formatter=lambda line: measurer.ass_text(line, direction="ltr"))
    with tempfile.TemporaryDirectory() as tmp:
        ass_path = os.path.join(tmp, "caps.ass")
        document.write(ass_path)
        png_path = os.path.join(tmp, "frame.png")
        subprocess.run(
            [
                shutil.which("ffmpeg") or "ffmpeg",
                "-hide_banner",
                "-y",
                "-f",
                "lavfi",
                "-i",
                "color=c=black:s=%dx%d:d=1" % (width, height),
                "-vf",
                "ass=%s" % escape_filter_path(os.path.basename(ass_path)),
                "-frames:v",
                "1",
                png_path,
            ],
            check=True,
            capture_output=True,
            cwd=tmp,
        )
        with Image.open(png_path) as image:
            return image.convert("L").copy(), measurer


def ink_box(image, threshold=40):
    return image.point(lambda value: 255 if value > threshold else 0).getbbox()


@unittest.skipUnless(have_ffmpeg(), "ffmpeg with libass is not installed")
@unittest.skipUnless(Image is not None, "Pillow is not installed")
@unittest.skipUnless(have_exact_backend(), "Pillow with Raqm is not installed")
class DrawnTests(unittest.TestCase):
    """Every line of every language is drawn at the width it was measured at."""

    def test_each_language_draws_inside_the_frame(self):
        for language, case in CASES.items():
            with self.subTest(language):
                if face_or_skip(case["text"]).missing(case["text"]):
                    self.skipTest("no installed face covers %s" % language)
                result, measurer = wrap(case["text"])
                image, drawn_measurer = render_lines(result.lines)
                box = ink_box(image)
                self.assertIsNotNone(box, "nothing was drawn for %s" % language)
                widest = max(result.lines, key=measurer.width)
                measured = measurer.width(widest)
                drawn = box[2] - box[0]
                ratio = drawn / measured
                self.assertGreater(ratio, 0.93, "%s drew %.0f%%" % (language, ratio * 100))
                self.assertLess(ratio, 1.04, "%s drew %.0f%%" % (language, ratio * 100))

    def test_a_german_compound_is_drawn_not_overflowed(self):
        case = CASES["German"]
        if face_or_skip(case["text"]).missing(case["text"]):
            self.skipTest("no installed face covers the German line")
        result, measurer = wrap(case["text"])
        longest = max(result.lines, key=measurer.width)
        image, _measurer = render_lines([longest], width=PRESET.width, height=300)
        box = ink_box(image)
        self.assertIsNotNone(box)
        self.assertLessEqual(box[2], MAX_WIDTH + 8, "a German line ran past the safe area")

    def test_a_french_line_is_drawn_with_its_narrow_spaces(self):
        case = CASES["French"]
        if face_or_skip(case["text"]).missing(case["text"]):
            self.skipTest("no installed face covers the French line")
        result, measurer = wrap(case["text"])
        line = next(line for line in result.lines if "\u202f" in line)
        image, _measurer = render_lines([line], width=1400, height=200)
        box = ink_box(image)
        self.assertIsNotNone(box)
        ratio = (box[2] - box[0]) / measurer.width(line)
        self.assertGreater(ratio, 0.93, "%.0f%%" % (ratio * 100))
        self.assertLess(ratio, 1.04, "%.0f%%" % (ratio * 100))


if __name__ == "__main__":
    unittest.main()
