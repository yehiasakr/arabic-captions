"""Render tests: does libass draw what the measurer promised?

These need ffmpeg with libass, libfribidi and libharfbuzz - the same build
anyone burning captions needs. They are skipped when ffmpeg is absent.
"""

import os
import shutil
import subprocess
import tempfile
import unittest

from satar.ass import AssDocument, Style
from satar.burn import escape_filter_path, probe_size
from satar.fonts import FontError
from satar.breaks import wrap

from .helpers import exact_measurer, have_ffmpeg, make_video

try:
    from PIL import Image
except Exception:  # pragma: no cover
    Image = None

LINE = "الحرب غيّرت الاقتصاد المصري بنسبة 12.5%، وهذا تقرير BNP Paribas"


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


def render_line(text, width=2600, height=220, em_px=64, family=None):
    """Render one line into a PNG and return the image."""
    measurer = exact_measurer(em_px, family=family)
    style = Style(
        font_name=measurer.face.family,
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
    document.add_lines(0, 5, [text], formatter=measurer.ass_text)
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
        """The width guarantee cannot depend on which fonts a machine has.

        A run the caption font cannot draw is named and sized explicitly, so
        the drawn width is the measured width whatever fontconfig would have
        substituted. Latin-only fonts are in the list on purpose: that is the
        case that used to drift to 0.80.
        """
        tried = 0
        for family in CALIBRATION_FONTS:
            try:
                image, measurer = render_line("تقرير BNP Paribas", family=family)
            except unittest.SkipTest:
                continue
            except FontError:
                continue
            box = ink_box(image)
            self.assertIsNotNone(box, "nothing drawn for %s" % family)
            drawn = box[2] - box[0]
            measured = measurer.width("تقرير BNP Paribas")
            ratio = drawn / measured
            tried += 1
            self.assertGreater(
                ratio, 0.93, "%s drew %.0f%% of the measured width" % (family, ratio * 100)
            )
            self.assertLess(
                ratio, 1.04, "%s drew %.0f%% of the measured width" % (family, ratio * 100)
            )
        if tried == 0:
            self.skipTest("none of the calibration fonts are installed")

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
        from satar.burn import burn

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
