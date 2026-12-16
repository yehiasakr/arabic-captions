"""Check that a line measures what libass draws, for every font installed.

    python3 docs/check_calibration.py
    python3 docs/check_calibration.py --font "Noto Naskh Arabic" --text "تقرير BNP Paribas"

Prints measured width, the ink ffmpeg drew, and the ratio between them. The
tests assert 0.93 to 1.04; run this when a machine disagrees, because it
shows which font is off rather than just that something is.
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from PIL import Image  # noqa: E402

from satar.ass import AssDocument, Style  # noqa: E402
from satar.fonts import FontError, load_face  # noqa: E402
from satar.widths import Measurer  # noqa: E402

FONTS = (
    "Noto Sans Arabic",
    "Noto Naskh Arabic",
    "Noto Kufi Arabic",
    "DejaVu Sans",
    "DejaVu Serif",
)
TEXTS = (
    "تقرير BNP Paribas",
    "الحرب غيّرت الاقتصاد المصري بنسبة",
    "12.5% من عائدات قناة السويس",
    "الحرب غيّرت الاقتصاد المصري بنسبة 12.5%، وهذا تقرير BNP Paribas",
)


def ratio(family: str, text: str, em_px: int = 64):
    face = load_face(family, bold=True)
    measurer = Measurer(face, em_px, backend="pil")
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
    document = AssDocument(width=2600, height=220, style=style)
    document.add_lines(0, 5, [text], formatter=measurer.ass_text)
    with tempfile.TemporaryDirectory() as tmp:
        document.write(os.path.join(tmp, "c.ass"))
        subprocess.run(
            ["ffmpeg", "-hide_banner", "-y", "-f", "lavfi",
             "-i", "color=c=black:s=2600x220:d=1", "-vf", "ass=c.ass",
             "-frames:v", "1", "c.png"],
            check=True, capture_output=True, cwd=tmp,
        )
        with Image.open(os.path.join(tmp, "c.png")) as image:
            grey = image.convert("L")
            box = grey.point(lambda value: 255 if value > 40 else 0).getbbox()
    drawn = box[2] - box[0]
    measured = measurer.width(text)
    return measured, drawn, drawn / measured


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--font", action="append", help="font family to check (repeatable)")
    parser.add_argument("--text", action="append", help="text to check (repeatable)")
    parser.add_argument("--em", type=int, default=64)
    args = parser.parse_args()

    fonts = args.font or list(FONTS)
    texts = args.text or list(TEXTS)
    failures = 0
    for family in fonts:
        try:
            load_face(family, bold=True)
        except FontError:
            print("%-18s not installed" % family)
            continue
        face = load_face(family, bold=True)
        print("== %s" % family)
        for text in texts:
            measured, drawn, value = ratio(family, text, args.em)
            if face.missing(text):
                # the substituted run's width belongs to libass, not to satar
                print(
                    "   sub measured=%7.1f drawn=%5d ratio=%.4f  %s"
                    % (measured, drawn, value, text[:46])
                )
                continue
            good = 0.93 <= value <= 1.04
            failures += 0 if good else 1
            print(
                "   %s measured=%7.1f drawn=%5d ratio=%.4f  %s"
                % ("ok " if good else "BAD", measured, drawn, value, text[:46])
            )
    print("\n%d out of range" % failures)
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
