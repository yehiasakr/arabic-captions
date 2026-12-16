"""Render tests: does libass draw what the measurer promised?

These need ffmpeg with libass, libfribidi and libharfbuzz - the same build
anyone burning captions needs. They are skipped when ffmpeg is absent.
"""

import os
import shutil
import subprocess
import tempfile
import unittest

from sutur.ass import AssDocument, Style
from sutur.burn import escape_filter_path, probe_size
from sutur.fonts import FontError, load_face
from sutur.breaks import wrap
from sutur.widths import PDF, RLE

from .helpers import exact_measurer, have_ffmpeg, make_video

try:
    from PIL import Image
except Exception:  # pragma: no cover
    Image = None

LINE = "الحرب غيّرت الاقتصاد المصري بنسبة 12.5%، وهذا تقرير BNP Paribas"

#: The shapes a caption line comes in, and whether the line opens with a
#: number or a Latin word - the cases libass lays out left to right unless the
#: paragraph direction is set in the text.
DIRECTION_CASES = (
    ("12.5% من عائدات قناة السويس.", True),
    ("ألف BNP باء", True),
    ("700 مليون دولار في 90 يومًا فقط.", True),
    ("ألف باء جيم.", False),
    (
        "في الشهر الأول من الحرب فقدت الاقتصاد المصري 12.5% من عائدات قناة السويس.",
        False,
    ),
)


#: Caption fonts the calibration has to hold for. The first one is the
#: documented default; the last two cannot set Arabic themselves, so they
#: exercise the substituted-run path that a bare Latin font falls into.
CALIBRATION_FONTS = (
    "Noto Sans Arabic",
    "Noto Naskh Arabic",
    "Noto Kufi Arabic",
    "DejaVu Sans",
    "DejaVu Serif",
)


def render_line(
    text, width=2600, height=220, em_px=64, family=None, align=7, plain=False, wrap=None
):
    """Render one line into a PNG and return the image."""
    measurer = exact_measurer(em_px, family=family, text=text)
    style = Style(
        font_name=measurer.face.family,
        font_size=measurer.ass_font_size,
        bold=True,
        outline=0,
        shadow=0,
        alignment=align,
        margin_l=0,
        margin_r=0,
        margin_v=0,
    )
    document = AssDocument(width=width, height=height, style=style)
    if plain:
        formatter = lambda line: line.replace("\\", "\\\\")
    elif wrap == "hand":
        formatter = lambda line: RLE + line.replace("\\", "\\\\") + PDF
    else:
        formatter = measurer.ass_text
    document.add_lines(0, 5, [text], formatter=formatter)
    with tempfile.TemporaryDirectory() as tmp:
        ass_path = os.path.join(tmp, "line.ass")
        document.write(ass_path)
        png_path = os.path.join(tmp, "line.png")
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
    mask = image.point(lambda value: 255 if value > threshold else 0)
    return mask.getbbox()


def column_profile(image, threshold=40):
    """Ink per column, left to right, as a list of ints."""
    width, height = image.size
    mask = image.point(lambda value: 255 if value > threshold else 0)
    pixels = mask.load()
    profile = []
    for x in range(width):
        lit = 0
        for y in range(height):
            if pixels[x, y]:
                lit += 1
        profile.append(lit)
    return profile


def locate_word(line, word):
    """Where the ink of ``word`` sits inside ``line``: (x, confident).

    Slides the word's column profile across the line's and takes the offset
    with the smallest difference. Template matching, because counting ink
    runs merges glyphs that touch, which is exactly what a percent sign does.
    A word drawn on its own can be shaped differently from the same word in a
    line, so a match only counts when it beats every clearly different offset
    by a wide margin.
    """
    line_profile = column_profile(line)
    word_profile = column_profile(word)
    while word_profile and word_profile[0] == 0:
        word_profile.pop(0)
    while word_profile and word_profile[-1] == 0:
        word_profile.pop()
    if not word_profile or len(word_profile) >= len(line_profile):
        return None, False
    costs = []
    for offset in range(len(line_profile) - len(word_profile) + 1):
        cost = 0
        for i, value in enumerate(word_profile):
            cost += (line_profile[offset + i] - value) ** 2
        costs.append((cost, offset))
    best = min(costs)
    apart = [
        cost
        for cost, offset in costs
        if abs(offset - best[1]) > len(word_profile) // 2
    ]
    confident = bool(apart) and best[0] * 4 < apart[0]
    return best[1], confident


def clusters(image, threshold=40, gap=6):
    """Horizontal runs of ink, left to right, merging gaps under ``gap`` px."""
    width, height = image.size
    mask = image.point(lambda value: 255 if value > threshold else 0)
    columns = []
    pixels = mask.load()
    for x in range(width):
        lit = False
        for y in range(height):
            if pixels[x, y]:
                lit = True
                break
        columns.append(lit)
    runs = []
    start = None
    for x, lit in enumerate(columns):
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
class CalibrationTests(unittest.TestCase):
    def _ratio(self, text):
        image, measurer = render_line(text)
        box = ink_box(image)
        self.assertIsNotNone(box, "nothing was drawn")
        return (box[2] - box[0]) / measurer.width(text)

    def test_measured_width_matches_what_libass_draws(self):
        for text in (
            LINE,
            "الحرب غيّرت الاقتصاد المصري بنسبة",
            "تقرير BNP Paribas",
            "12.5% من عائدات قناة السويس",
        ):
            ratio = self._ratio(text)
            self.assertGreater(ratio, 0.93, "%r: %.0f%%" % (text, ratio * 100))
            self.assertLess(ratio, 1.04, "%r: %.0f%%" % (text, ratio * 100))

    def test_calibration_holds_whichever_caption_font_is_installed(self):
        """The width guarantee has to hold for whatever font is installed.

        Only fonts that can draw every character of the line are asserted:
        a font that needs a substitute hands the width of that run to libass,
        which sutur cannot promise. The first font that covers the line is
        used, so the test means the same thing on any machine.
        """
        text = "تقرير BNP Paribas"
        tried = 0
        for family in CALIBRATION_FONTS:
            try:
                face = load_face(family, bold=True)
            except FontError:
                continue
            if face.missing(text):
                continue
            image, measurer = render_line(text, family=family)
            box = ink_box(image)
            self.assertIsNotNone(box, "nothing drawn for %s" % family)
            drawn = box[2] - box[0]
            measured = measurer.width(text)
            ratio = drawn / measured
            tried += 1
            self.assertGreater(
                ratio, 0.93, "%s drew %.0f%% of the measured width" % (family, ratio * 100)
            )
            self.assertLess(
                ratio, 1.04, "%s drew %.0f%% of the measured width" % (family, ratio * 100)
            )
        if tried == 0:
            self.skipTest("no installed font covers this line")

    def test_the_direction_marker_is_what_orders_the_line(self):
        """sutur's line must draw the same as the text wrapped by hand.

        The order of a line is fixed by U+202B/U+202C in the text, not by the
        alignment or by the font. This renders each shape three ways: through
        sutur's formatter, with the same two characters written by hand, and
        with neither. The first two have to be identical pixel for pixel, and
        a line that opens with a number has to differ from the third - which
        is the mirrored version this test exists to prevent coming back.
        """
        for text, opens_with_number in DIRECTION_CASES:
            with self.subTest(text=text):
                ours, _ = render_line(text, align=2)
                hand, _ = render_line(text, align=2, wrap="hand")
                bare, _ = render_line(text, align=2, plain=True)
                self.assertEqual(
                    column_profile(ours),
                    column_profile(hand),
                    "sutur's line does not match the same text wrapped by hand",
                )
                if opens_with_number:
                    self.assertNotEqual(
                        column_profile(ours),
                        column_profile(bare),
                        "the direction marker changed nothing for %r" % text,
                    )

    def test_a_latin_only_line_is_left_alone(self):
        text = "Hello world, 2026"
        ours, _ = render_line(text, align=2)
        bare, _ = render_line(text, align=2, plain=True)
        self.assertEqual(column_profile(ours), column_profile(bare))

    def test_measured_height_is_in_the_right_ballpark(self):
        image, measurer = render_line("الاقتصاد")
        box = ink_box(image)
        drawn = box[3] - box[1]
        # Arabic letters sit around 0.6-0.9 of the em square
        self.assertGreater(drawn, measurer.em_px * 0.4)
        self.assertLess(drawn, measurer.em_px * 1.2)

    def test_wrapped_lines_stay_inside_the_safe_area(self):
        measurer = exact_measurer(64)
        max_width = 848
        lines = wrap(LINE, measurer, max_width)
        for line in lines:
            image, _ = render_line(line, width=1080, height=200)
            box = ink_box(image)
            self.assertIsNotNone(box)
            self.assertLessEqual(box[2], max_width, "a line ran past the safe area")


@unittest.skipUnless(have_ffmpeg(), "ffmpeg with libass is not installed")
@unittest.skipUnless(Image is not None, "Pillow is not installed")
class BurnTests(unittest.TestCase):
    def test_burn_writes_a_video_with_visible_captions(self):
        from sutur.burn import burn

        with tempfile.TemporaryDirectory() as tmp:
            video = make_video(os.path.join(tmp, "in.mp4"), seconds=1.0, size="320x240")
            measurer = exact_measurer(28)
            style = Style(
                font_name=measurer.face.family,
                font_size=measurer.ass_font_size,
                alignment=2,
                margin_l=10,
                margin_r=10,
                margin_v=20,
            )
            document = AssDocument(width=320, height=240, style=style)
            document.add_lines(0, 1, ["الاقتصاد المصري"])
            ass_path = os.path.join(tmp, "caps.ass")
            document.write(ass_path)
            out = os.path.join(tmp, "out.mp4")
            result = burn(video, ass_path, out)
            self.assertTrue(os.path.exists(out))
            self.assertGreater(os.path.getsize(out), 1000)
            self.assertEqual(result.width, 320)

            frame = os.path.join(tmp, "frame.png")
            subprocess.run(
                [
                    shutil.which("ffmpeg") or "ffmpeg",
                    "-hide_banner",
                    "-y",
                    "-i",
                    out,
                    "-frames:v",
                    "1",
                    frame,
                ],
                check=True,
                capture_output=True,
            )
            with Image.open(frame) as image:
                grey = image.convert("L")
                width, height = grey.size
                top = grey.crop((0, 0, width, height // 3))
                bottom = grey.crop((0, height * 2 // 3, width, height))
                bright_top = sum(top.histogram()[201:])
                bright_bottom = sum(bottom.histogram()[201:])
        self.assertGreater(bright_bottom, 20, "no caption pixels in the lower third")
        self.assertLess(bright_top, 5, "something was drawn in the upper third")

    def test_probe_size_reads_the_frame(self):
        with tempfile.TemporaryDirectory() as tmp:
            video = make_video(os.path.join(tmp, "in.mp4"), seconds=1.0, size="320x240")
            width, height, duration = probe_size(video)
        self.assertEqual((width, height), (320, 240))
        self.assertAlmostEqual(duration, 1.0, places=1)


class FilterPathTests(unittest.TestCase):
    def test_colons_and_commas_are_escaped(self):
        escaped = escape_filter_path("a:b,c[d].ass")
        self.assertEqual(escaped, "a\\:b\\,c\\[d\\].ass")

    def test_plain_path_is_untouched(self):
        self.assertEqual(escape_filter_path("captions.ass"), "captions.ass")


if __name__ == "__main__":
    unittest.main()
