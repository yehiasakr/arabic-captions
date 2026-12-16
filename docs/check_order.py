"""Where does each word of a caption land? Prints the drawn order.

    python3 docs/check_order.py --text "فقد الاقتصاد المصري 12.5%"
    python3 docs/check_order.py --text "ألف BNP باء" --font "Noto Sans Arabic"

Renders the line the way sutur burns it, renders each word on its own, and
finds each word's ink inside the line by matching ink columns. If the words
land right to left, the line reads the way Arabic is read. If they land left
to right, the line is mirrored, and the number at the end says so.
"""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from PIL import Image  # noqa: E402

from sutur.ass import AssDocument, Style  # noqa: E402
from sutur.burn import escape_filter_path  # noqa: E402
from sutur.fonts import FontError, load_default_face, load_face  # noqa: E402
from sutur.widths import Measurer  # noqa: E402


def render(text, em_px, family, align, width=2600, height=240):
    if family:
        try:
            face = load_face(family, bold=True)
        except FontError:
            sys.exit("no font called %r on this machine" % family)
    else:
        face = load_default_face(bold=True, text=text)
    measurer = Measurer(face, em_px, backend="pil")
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
    document.add_lines(0, 5, [text], formatter=measurer.ass_text)
    with tempfile.TemporaryDirectory() as tmp:
        document.write(os.path.join(tmp, "line.ass"))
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
                "ass=%s" % escape_filter_path("line.ass"),
                "-frames:v",
                "1",
                "line.png",
            ],
            check=True,
            capture_output=True,
            cwd=tmp,
        )
        with Image.open(os.path.join(tmp, "line.png")) as image:
            return image.convert("L").copy()


def column_profile(image, threshold=40):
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


def locate(line, word):
    """(x, confident) for the best match of ``word`` inside ``line``.

    A word rendered on its own can be shaped differently from the same word
    inside a line - a trailing percentage, for one - so the match is scored:
    a match only counts when it beats every clearly different offset by a
    wide margin. Unconfident matches are printed but left out of the verdict.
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
    costs.sort()
    best_cost, best_offset = costs[0]
    apart = [
        cost
        for cost, offset in costs
        if abs(offset - best_offset) > len(word_profile) // 2
    ]
    confident = bool(apart) and best_cost * 4 < apart[0]
    return best_offset, confident


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--text", required=True)
    parser.add_argument("--font", default=None)
    parser.add_argument("--em", type=float, default=64.0)
    parser.add_argument("--align", type=int, default=2)
    args = parser.parse_args(argv)

    line = render(args.text, args.em, args.font, args.align)
    width = line.size[0]
    print("text  %s" % args.text)
    print("align %d, %g px em" % (args.align, args.em))
    positions = []
    weak = 0
    for word in args.text.split():
        found, confident = locate(line, render(word, args.em, args.font, args.align))
        if found is None:
            print("  %-24s (could not locate)" % word)
            continue
        print(
            "  %-24s x=%4d of %d%s"
            % (word, found, width, "" if confident else "   (weak match, not counted)")
        )
        if confident:
            positions.append(found)
        else:
            weak += 1
    if weak:
        print(
            "%d word(s) matched weakly; the verdict below uses only the rest"
            % weak
        )
    if len(positions) < 2:
        print("not enough words matched to judge the order")
        return 0
    if all(a > b for a, b in zip(positions, positions[1:])):
        print("order right to left: reads correctly")
    elif all(a < b for a, b in zip(positions, positions[1:])):
        print("order left to right: MIRRORED")
    else:
        print("order mixed: %s" % positions)
    return 0


if __name__ == "__main__":
    sys.exit(main())
