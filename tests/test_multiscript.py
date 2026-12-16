"""One subtitle file, several scripts.

What 2.0.0 adds, and what these tests hold it to:

* every caption carries its own base direction, decided from its own
  characters, so Hebrew, Persian, Arabic and English captions in one file each
  read the right way;
* every caption is set in a face that can draw it, chosen from the caption's
  own script, at one em size across the file;
* the line breaks stay on words wherever the script has spaces, and the
  measurement stays font-real - the widths asserted here are the widths libass
  actually draws, not the widths the estimate backend guesses;
* a script with no spaces between words is broken between characters, and the
  one script that needs a dictionary says so instead of pretending.

The rendering tests need ffmpeg with libass and Pillow with Raqm, and skip when
this machine has no font for the script being tested.
"""

import os
import shutil
import subprocess
import tempfile
import unittest

from sutur.ass import AssDocument, Style
from sutur.breaks import break_unspaced, text_direction, wrap_report
from sutur.burn import escape_filter_path
from sutur.fonts import FontError
from sutur.scripts import caption_script, script_of, scripts_in
from sutur.subtitles import Cue, build_scripted_events
from sutur.widths import LRE, PDF, RLE, MeasurerChooser, have_exact_backend

from .helpers import have_ffmpeg

try:
    from PIL import Image
except Exception:  # pragma: no cover
    Image = None

#: label, text, script, direction. One caption each, in the scripts sutur
#: claims in the README.
CASES = (
    ("latin", "Hello world, this line is in English", "latin", "ltr"),
    ("cyrillic", "Привет мир, это по-русски", "cyrillic", "ltr"),
    ("greek", "Καλημέρα κόσμε, αυτό είναι ελληνικά", "greek", "ltr"),
    ("hebrew", "שלום עולם, זה כתוב בעברית", "hebrew", "rtl"),
    ("devanagari", "नमस्ते दुनिया, यह हिंदी में लिखा है", "devanagari", "ltr"),
    (
        "mixed arabic and latin",
        "الحرب غيّرت الاقتصاد المصري بنسبة 12.5%، وهذا تقرير BNP Paribas",
        "arabic",
        "rtl",
    ),
    ("han", "你好世界今天天气很好我们一起去公园散步吧", "han", "ltr"),
)

#: Faces drawn for a script. A caption in one of these scripts has to come out
#: on a face the fontconfig lists for that script, not on the Arabic default.
SCRIPT_FAMILY_MARKERS = {
    "hebrew": ("hebrew",),
    "devanagari": ("devanagari",),
    "han": ("cjk", "sc", "jp", "kr", "fallback", "hei", "song", "ming"),
}


def chooser(**kwargs):
    return MeasurerChooser(64, bold=True, **kwargs)


def face_for(text, **kwargs):
    """The face sutur picks for ``text``, or a skip when it is not installed."""
    try:
        face = chooser(**kwargs).face_for(text)
    except FontError:
        raise unittest.SkipTest("no font for %s on this machine" % caption_script(text))
    return face


def missing_letters(face, text):
    """Characters of ``text`` a face cannot draw that anyone would notice.

    ASCII punctuation is left out: Noto Sans Hebrew has no ASCII comma, and a
    comma borrowed from another face is invisible at caption size. A borrowed
    letter is not.
    """
    return [char for char in face.missing(text) if not char.isascii()]


def covering_face_or_skip(text, **kwargs):
    """The face sutur picks, provided it can draw every character of the text."""
    face = face_for(text, **kwargs)
    missing = missing_letters(face, text)
    if missing:
        raise unittest.SkipTest(
            "%s has no glyph for %s" % (face.family, " ".join(missing[:4]))
        )
    return face


# --------------------------------------------------------------------------
# classification
# --------------------------------------------------------------------------


class ScriptOfTests(unittest.TestCase):
    def test_each_script_is_named(self):
        self.assertEqual(script_of("ا"), "arabic")
        self.assertEqual(script_of("ש"), "hebrew")
        self.assertEqual(script_of("क"), "devanagari")
        self.assertEqual(script_of("П"), "cyrillic")
        self.assertEqual(script_of("Ω"), "greek")
        self.assertEqual(script_of("A"), "latin")
        self.assertEqual(script_of("你"), "han")
        self.assertEqual(script_of("あ"), "kana")
        self.assertEqual(script_of("ก"), "thai")

    def test_punctuation_and_digits_belong_to_no_script(self):
        # A caption of "12.5%" must not decide the script of the file.
        for char in "12.5%،؛؟!-— \u202b\u202c":
            self.assertEqual(script_of(char), "common", repr(char))

    def test_an_unlisted_script_is_other(self):
        self.assertEqual(script_of("ሰ"), "other")  # Ethiopic

    def test_scripts_in_order_of_first_appearance(self):
        self.assertEqual(scripts_in("abc مرحبا abc"), ["latin", "arabic"])


class CaptionScriptTests(unittest.TestCase):
    def test_arabic_wins_whenever_it_is_present(self):
        # ten Latin letters and five Arabic ones, and this is still an Arabic
        # caption: it is the Arabic that has to be set well.
        self.assertEqual(caption_script("تقرير BNP Paribas"), "arabic")

    def test_otherwise_the_longest_run_wins(self):
        self.assertEqual(caption_script("שלום עולם hello"), "hebrew")
        self.assertEqual(caption_script("hello שלום"), "latin")

    def test_text_with_no_letters_falls_back_to_arabic(self):
        self.assertEqual(caption_script("12.5%"), "arabic")
        self.assertEqual(caption_script(""), "arabic")


class DirectionTests(unittest.TestCase):
    def test_direction_comes_from_the_first_strong_character(self):
        for label, text, _script, direction in CASES:
            self.assertEqual(text_direction(text), direction, label)

    def test_a_latin_first_line_in_an_arabic_caption_is_still_arabic(self):
        # the cue decides, not the line
        self.assertEqual(text_direction("BNP Paribas تقرير"), "ltr")
        self.assertEqual(text_direction("تقرير BNP Paribas"), "rtl")


# --------------------------------------------------------------------------
# the face per caption
# --------------------------------------------------------------------------


class FacePerScriptTests(unittest.TestCase):
    def test_every_script_is_set_in_a_face_that_can_draw_it(self):
        for label, text, script, _direction in CASES:
            with self.subTest(label):
                face = face_for(text)
                if script == "arabic":
                    # Noto Sans Arabic has no Latin, and that is the documented
                    # trade-off: the Arabic is the caption, so it is set in a
                    # face drawn for Arabic and the Latin run is pinned instead.
                    self.assertTrue(face.covers("arabic"))
                    continue
                self.assertTrue(face.covers(script), face.family)
                self.assertEqual(missing_letters(face, text), [], face.family)

    def test_the_face_is_one_drawn_for_the_script(self):
        for script, markers in SCRIPT_FAMILY_MARKERS.items():
            text = dict((case[2], case[1]) for case in CASES)[script]
            with self.subTest(script):
                face = covering_face_or_skip(text)
                stem = os.path.basename(face.path).lower()
                self.assertTrue(
                    any(marker in stem for marker in markers),
                    "%s is not a face drawn for %s" % (face.family, script),
                )

    def test_mixed_arabic_and_latin_stays_on_one_face(self):
        text = CASES[5][1]
        chooser_ = chooser()
        measurers = {id(chooser_.measurer_for(text)) for _ in range(3)}
        self.assertEqual(len(measurers), 1)
        self.assertEqual(chooser_.face_for(text).family, face_for("تقرير الاقتصاد").family)

    def test_one_em_size_across_scripts(self):
        # the point of the library: every caption is the same size on screen,
        # whatever face it is set in, so the ASS Fontsize differs per face.
        sizes = {}
        for label, text, _script, _direction in CASES:
            try:
                measurer = chooser().measurer_for(text)
            except FontError:
                continue
            sizes[label] = measurer.ass_font_size
            self.assertAlmostEqual(measurer.em_px, 64.0)
        self.assertTrue(sizes)
        if len(sizes) > 1:
            self.assertGreater(max(sizes.values()), min(sizes.values()) * 1.2)

    def test_a_pinned_font_that_cannot_draw_the_caption_is_refused(self):
        # --font on a script it cannot set would be drawn by libass in a font
        # nobody chose, at a size sutur cannot measure.
        latin_face = None
        for family in ("DejaVu Serif", "Noto Sans Thai", "Noto Sans Hebrew"):
            try:
                candidate = chooser(family=family).face_for("abc")
            except FontError:
                continue
            if not candidate.covers("arabic"):
                latin_face = candidate
                break
        if latin_face is None:
            self.skipTest("no Latin-only font on this machine")
        with self.assertRaises(FontError) as caught:
            chooser(family=latin_face.family).face_for("نص عربي")
        self.assertIn("no Arabic glyphs", str(caught.exception))


# --------------------------------------------------------------------------
# the ASS a multi-script file produces
# --------------------------------------------------------------------------


def build_document(
    texts,
    em_px=64,
    width=2000,
    height=320,
    max_width=None,
    align=7,
    max_lines=3,
    fallback_matched=False,
):
    """Build the ASS document the CLI would build for these captions."""
    cues = [Cue(float(index), float(index) + 5.0, [text]) for index, text in enumerate(texts)]
    chooser_ = chooser(fallback_matched=fallback_matched)
    dominant = chooser_.dominant_face([cue.text for cue in cues])
    chooser_.set_document_face(dominant)
    events = build_scripted_events(
        cues, chooser_, max_width or (width - 80), max_lines
    )
    style = Style(
        font_name=dominant.family,
        font_size=chooser_.measurer_for_face(dominant).ass_font_size,
        bold=True,
        outline=0,
        shadow=0,
        alignment=align,
        margin_l=0,
        margin_r=0,
        margin_v=0,
    )
    document = AssDocument(width=width, height=height, style=style)
    for event in events:
        document.add_lines(
            event.start,
            event.end,
            event.lines,
            formatter=lambda line, m=event.measurer, d=event.direction: m.ass_text(
                line, direction=d
            ),
        )
    return document, events


def event_texts(document):
    return [line.split(",,", 1)[1] for line in document.events]


class AssPerCueTests(unittest.TestCase):
    def test_each_caption_carries_its_own_direction_marker(self):
        texts = [case[1] for case in CASES]
        document, events = build_document(texts)
        self.assertEqual(len(events), len(texts))
        for event, (label, text, _script, direction) in zip(events, CASES):
            with self.subTest(label):
                self.assertEqual(event.direction, direction)
                body = event_texts(document)[events.index(event)]
                marker = RLE if direction == "rtl" else LRE
                self.assertIn(marker, body, body)
                self.assertTrue(body.endswith(PDF), body)

    def test_each_caption_names_its_own_face_when_it_differs_from_the_style(self):
        texts = ["Hello world, this line is in English", "تقرير الاقتصاد المصري"]
        document, events = build_document(texts)
        bodies = event_texts(document)
        style_family = document.style.font_name
        for event, body in zip(events, bodies):
            family = event.measurer.face.family
            if family == style_family:
                self.assertNotIn("\\fn", body, body)
            else:
                self.assertIn("\\fn%s" % family, body, body)

    def test_one_file_holds_several_faces(self):
        texts = [case[1] for case in CASES]
        document, events = build_document(texts)
        families = {event.measurer.face.family for event in events}
        self.assertGreaterEqual(len(families), 3, families)
        self.assertEqual(len({event.measurer.em_px for event in events}), 1)

    def test_a_pure_arabic_file_keeps_the_arabic_path(self):
        # nothing to choose between: one face, no event overrides, RLE per line
        texts = [
            "في الشهر الأول من الحرب، فقد الاقتصاد المصري 12.5% من عائدات قناة السويس.",
            "الرقم يبدو صغيرًا لكنه يعادل 700 مليون دولار في 90 يومًا فقط.",
        ]
        document, events = build_document(texts, width=1080, height=1920, max_width=848)
        for body in event_texts(document):
            self.assertNotIn("\\fn", body)
            self.assertNotIn("\\an", body)
            self.assertIn(RLE, body)
            self.assertNotIn(LRE, body)
        self.assertEqual(len({event.measurer.face.path for event in events}), 1)


# --------------------------------------------------------------------------
# no-space scripts
# --------------------------------------------------------------------------


class NoSpaceScriptTests(unittest.TestCase):
    HAN = "你好世界今天天气很好我们一起去公园散步吧"

    def test_chinese_is_broken_between_characters(self):
        face = covering_face_or_skip(self.HAN)
        measurer = chooser().measurer_for_face(face)
        result = wrap_report(self.HAN, measurer, 400)
        self.assertGreater(len(result.lines), 2)
        self.assertEqual("".join(result.lines), self.HAN)
        self.assertEqual(result.broken_words, [])
        for line in result.lines:
            self.assertLessEqual(measurer.width(line), 400.5, line)

    def test_a_closing_mark_never_opens_a_line(self):
        text = "他说你好。然后走了。"
        face = covering_face_or_skip(text)
        measurer = chooser().measurer_for_face(face)
        lines = break_unspaced(text, measurer, measurer.width("他说你") + 1)
        self.assertEqual("".join(lines), text)
        for line in lines:
            self.assertNotIn(line[0], "。、，！？", line)

    def test_thai_is_reported_as_unbroken_by_words(self):
        text = "สวัสดีชาวโลก"
        face = covering_face_or_skip(text)
        measurer = chooser().measurer_for_face(face)
        result = wrap_report(text, measurer, measurer.width("สวัสดี") + 1)
        self.assertEqual(result.dictionary_scripts, ["thai"])
        self.assertTrue(result.notes)
        self.assertIn("dictionary", " ".join(result.notes))


# --------------------------------------------------------------------------
# what libass draws
# --------------------------------------------------------------------------


def render(document, width, height, frames=1):
    """Render the document into a grey image."""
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
                "color=c=black:s=%dx%d:d=2" % (width, height),
                "-vf",
                "ass=%s" % escape_filter_path(os.path.basename(ass_path)),
                "-frames:v",
                str(frames),
                png_path,
            ],
            check=True,
            capture_output=True,
            cwd=tmp,
        )
        with Image.open(png_path) as image:
            return image.convert("L").copy()


def ink_box(image, threshold=40):
    return image.point(lambda value: 255 if value > threshold else 0).getbbox()


def clusters(image, threshold=40, gap=8):
    """Horizontal runs of ink, left to right, merging gaps under ``gap`` px."""
    mask = image.point(lambda value: 255 if value > threshold else 0)
    width, height = mask.size
    pixels = mask.load()
    runs = []
    start = None
    for x in range(width):
        lit = any(pixels[x, y] for y in range(height))
        if lit and start is None:
            start = x
        elif not lit and start is not None:
            runs.append([start, x])
            start = None
    if start is not None:
        runs.append([start, width])
    merged = []
    for run in runs:
        if merged and run[0] - merged[-1][1] < gap:
            merged[-1][1] = run[1]
        else:
            merged.append(run)
    return merged


@unittest.skipUnless(have_ffmpeg(), "ffmpeg with libass is not installed")
@unittest.skipUnless(Image is not None, "Pillow is not installed")
@unittest.skipUnless(have_exact_backend(), "Pillow with Raqm is not installed")
class DrawnWidthTests(unittest.TestCase):
    """The width sutur measured is the width libass draws, for every script."""

    def ratio(self, text, fallback_matched=False):
        document, events = build_document(
            [text],
            width=2400,
            height=400,
            max_width=2300,
            fallback_matched=fallback_matched,
        )
        if not events:
            self.skipTest("no caption was produced")
        image = render(document, 2400, 400)
        box = ink_box(image)
        self.assertIsNotNone(box, "nothing was drawn for %r" % text)
        drawn = box[2] - box[0]
        measured = events[0].measurer.width(events[0].text)
        return drawn / measured, events[0]

    def test_every_script_draws_at_the_width_sutur_measured(self):
        for label, text, script, _direction in CASES:
            with self.subTest(label):
                if script == "arabic":
                    # the Latin run is drawn from another face, so its width
                    # belongs to libass unless the run is pinned; asserted
                    # separately below
                    continue
                covering_face_or_skip(text)
                ratio, _event = self.ratio(text)
                self.assertGreater(ratio, 0.93, "%s: %.0f%%" % (label, ratio * 100))
                self.assertLess(ratio, 1.04, "%s: %.0f%%" % (label, ratio * 100))

    def test_a_mixed_line_measures_what_is_drawn_once_the_run_is_pinned(self):
        text = CASES[5][1]
        ratio, event = self.ratio(text, fallback_matched=True)
        self.assertEqual(event.direction, "rtl")
        self.assertGreater(ratio, 0.93, "%.0f%%" % (ratio * 100))
        self.assertLess(ratio, 1.04, "%.0f%%" % (ratio * 100))

    def render_line(self, text, direction, em_px=64, width=2400, height=200):
        """One caption line, formatted with an explicit direction."""
        face = face_for(text)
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
        document.add_lines(
            0,
            5,
            [text],
            formatter=lambda line: measurer.ass_text(line, direction=direction),
        )
        return render(document, width, height), measurer

    def test_the_cue_direction_orders_a_line_that_opens_in_another_script(self):
        """The caption's direction decides, not the line's first character.

        ``مرحبا Hello`` opens with Arabic, so libass left to itself reads the
        line right to left and puts ``Hello`` at the left edge. Inside a
        caption that reads left to right, the Arabic run comes first, at the
        left, and ``Hello`` follows it. The two renders are compared by which
        cluster at the left edge is as wide as the Arabic word.
        """
        text = "مرحبا Hello"
        left_to_right, measurer = self.render_line(text, "ltr")
        automatic, _ = self.render_line(text, None)
        arabic_width = measurer.width("مرحبا")

        self.assertNotEqual(
            left_to_right.tobytes(),
            automatic.tobytes(),
            "the direction argument changed nothing",
        )
        ltr_runs = clusters(left_to_right)
        auto_runs = clusters(automatic)
        self.assertGreaterEqual(len(ltr_runs), 2, ltr_runs)
        self.assertGreaterEqual(len(auto_runs), 2, auto_runs)
        ltr_first = ltr_runs[0][1] - ltr_runs[0][0]
        auto_first = auto_runs[0][1] - auto_runs[0][0]
        # left to right: the Arabic word is the leftmost ink
        self.assertLess(abs(ltr_first - arabic_width), arabic_width * 0.35, ltr_runs)
        # left to libass: it is not, and the Latin word is
        self.assertGreater(abs(auto_first - arabic_width), arabic_width * 0.35, auto_runs)

    def test_a_caption_that_opens_in_latin_is_left_to_right(self):
        text = "Hello world. تقرير عن الاقتصاد"
        _document, events = build_document([text], width=2400, height=400, max_width=2300)
        self.assertEqual(events[0].direction, "ltr")
        self.assertTrue(events[0].ass_lines()[0].startswith(LRE))

    def test_a_caption_that_opens_in_arabic_is_right_to_left(self):
        text = "تقرير عن الاقتصاد Hello world"
        _document, events = build_document([text], width=2400, height=400, max_width=2300)
        self.assertEqual(events[0].direction, "rtl")
        self.assertTrue(events[0].ass_lines()[0].startswith(RLE))


if __name__ == "__main__":
    unittest.main()
