"""Build the 'before' caption file the way most people write one.

Wrap on a character count, put the text in an ASS style, burn it. This is
the baseline docs/before.png is made from: it is not a strawman, it is the
usual recipe.
"""

import os
import sys
import textwrap

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from sutur.ass import AssDocument, Style

WIDTH = 1080
CHARS_PER_LINE = 40

style = Style(
    font_name="Noto Sans Arabic",
    font_size=135,          # ASS units for a 64px em in this font
    bold=True,
    outline=4,
    shadow=2,
    alignment=2,
    margin_l=96,
    margin_r=144,
    margin_v=380,
)
document = AssDocument(width=WIDTH, height=1920, style=style)

with open(sys.argv[1], encoding="utf-8") as handle:
    sentences = [line.strip() for line in handle if line.strip()]

for index, sentence in enumerate(sentences):
    lines = textwrap.wrap(sentence, width=CHARS_PER_LINE)
    document.add_lines(index * 3.0, index * 3.0 + 3.0, lines)

document.write(sys.argv[2])
print("wrote", sys.argv[2])
