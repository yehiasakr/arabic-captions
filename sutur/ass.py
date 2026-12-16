"""Write an ASS subtitle file libass can shape and burn.

Three details do the actual work:

``WrapStyle: 2``
    Tells libass not to re-wrap the text. Our line breaks are measured, so
    libass must keep them instead of applying its own character-count rules.

Logical order
    Text goes into the file in reading order. libass runs the Unicode bidi
    algorithm (fribidi) and shapes with HarfBuzz, so a line that mixes Arabic
    with ``12.5%`` or ``BNP Paribas`` comes out right without pre-shaping or
    reversing anything by hand.

Braces escaped
    ``{`` starts an override block in ASS, so literal braces in the text are
    written as ``\\{`` and ``\\}``. Percent signs, ampersands and underscores
    need no escaping.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import List, Sequence

__all__ = ["Style", "AssDocument", "ass_time", "escape_text", "colour", "ALIGN"]

#: ASS alignment codes (numpad layout).
ALIGN = {
    "bottom-left": 1,
    "bottom-center": 2,
    "bottom-right": 3,
    "middle-left": 4,
    "middle-center": 5,
    "middle-right": 6,
    "top-left": 7,
    "top-center": 8,
    "top-right": 9,
}


def ass_time(seconds: float) -> str:
    """Format seconds as ASS time: ``H:MM:SS.cc``."""
    if seconds < 0:
        seconds = 0.0
    centiseconds = int(round(seconds * 100))
    hours, rest = divmod(centiseconds, 360000)
    minutes, rest = divmod(rest, 6000)
    secs, cs = divmod(rest, 100)
    return "%d:%02d:%02d.%02d" % (hours, minutes, secs, cs)


def colour(value: str) -> str:
    """``#RRGGBB`` or ``&HBBGGRR&`` to an ASS ``&HAABBGGRR`` value."""
    text = value.strip()
    named = {
        "white": "#FFFFFF",
        "black": "#000000",
        "yellow": "#FFE14D",
        "red": "#FF4D4D",
        "none": None,
    }
    if text.lower() in named:
        text = named[text.lower()] or "#000000"
    if text.startswith("#"):
        digits = text[1:]
    elif text.upper().startswith("&H"):
        digits = text[2:].rstrip("&")
        if len(digits) == 6:  # BBGGRR
            digits = digits[4:6] + digits[2:4] + digits[0:2]
    else:
        digits = text
    if len(digits) != 6:
        raise ValueError("colour must look like #RRGGBB, got %r" % value)
    red, green, blue = digits[0:2], digits[2:4], digits[4:6]
    return "&H00%s%s%s" % (blue, green, red)


def escape_text(text: str) -> str:
    """Escape the two characters ASS treats as markup."""
    return text.replace("\\", "\\\\").replace("{", "\\{").replace("}", "\\}")


@dataclass
class Style:
    """One ASS style. Defaults are white text with a black outline."""

    name: str = "Caption"
    font_name: str = "Noto Sans Arabic"
    font_size: int = 62
    primary_colour: str = "&H00FFFFFF"
    secondary_colour: str = "&H00FFFFFF"
    outline_colour: str = "&H00000000"
    back_colour: str = "&H80000000"
    bold: bool = True
    italic: bool = False
    underline: bool = False
    strike_out: bool = False
    scale_x: int = 100
    scale_y: int = 100
    spacing: float = 0
    angle: float = 0
    border_style: int = 1
    outline: float = 4
    shadow: float = 2
    alignment: int = 2
    margin_l: int = 84
    margin_r: int = 148
    margin_v: int = 380
    encoding: int = 1

    def render(self) -> str:
        return "Style: " + ",".join(
            [
                self.name,
                self.font_name,
                "%g" % self.font_size,
                self.primary_colour,
                self.secondary_colour,
                self.outline_colour,
                self.back_colour,
                "-1" if self.bold else "0",
                "-1" if self.italic else "0",
                "-1" if self.underline else "0",
                "-1" if self.strike_out else "0",
                str(self.scale_x),
                str(self.scale_y),
                "%g" % self.spacing,
                "%g" % self.angle,
                str(self.border_style),
                "%g" % self.outline,
                "%g" % self.shadow,
                str(self.alignment),
                str(self.margin_l),
                str(self.margin_r),
                str(self.margin_v),
                str(self.encoding),
            ]
        )


STYLE_FORMAT = (
    "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, "
    "OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, "
    "ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, "
    "MarginL, MarginR, MarginV, Encoding"
)

EVENT_FORMAT = (
    "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text"
)


@dataclass
class AssDocument:
    """An ASS file: one style, one stream of timed captions."""

    width: int
    height: int
    style: Style
    title: str = "sutur captions"
    generator: str = "sutur"
    events: List[str] = field(default_factory=list)

    def add_lines(
        self,
        start: float,
        end: float,
        lines: Sequence[str],
        formatter=None,
        override: str = None,
    ) -> None:
        """Add one caption. ``lines`` are joined with a hard ``\\N`` break.

        ``formatter`` turns a line into ASS-ready text; by default only the
        two markup characters are escaped. Pass ``measurer.ass_text`` to keep
        substituted glyphs at the caption's size and the direction explicit.

        ``override`` is an override block written before the text, without its
        braces - ``\\an3`` to put one caption on the other side from the style,
        which is how a file of Arabic and Latin captions keeps each caption
        where its own direction says it belongs.
        """
        if not lines:
            return
        if formatter is None:
            formatter = escape_text
        body = "\\N".join(formatter(line) for line in lines)
        if override:
            body = "{%s}%s" % (override, body)
        self.events.append(
            "Dialogue: 0,%s,%s,%s,,0,0,0,,%s"
            % (ass_time(start), ass_time(end), self.style.name, body)
        )

    def add_text(self, start: float, end: float, text: str) -> None:
        self.add_lines(start, end, [text])

    def render(self) -> str:
        parts = [
            "[Script Info]",
            "; generated by %s" % self.generator,
            "Title: %s" % self.title,
            "ScriptType: v4.00+",
            "WrapStyle: 2",
            "ScaledBorderAndShadow: yes",
            "YCbCr Matrix: TV.709",
            "PlayResX: %d" % self.width,
            "PlayResY: %d" % self.height,
            "",
            "[V4+ Styles]",
            STYLE_FORMAT,
            self.style.render(),
            "",
            "[Events]",
            EVENT_FORMAT,
        ]
        parts.extend(self.events)
        return "\n".join(parts) + "\n"

    def write(self, path: str) -> str:
        with open(path, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(self.render())
        return path
