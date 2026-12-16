"""Frame presets: where captions can safely sit on each size he shoots for.

Each preset carries the numbers for its canonical frame. When the video is a
different size, the numbers are scaled to it, so a 720x1280 export of a Reels
video keeps the same proportions instead of putting the text in the wrong
place.

The margins are the ones that clear the interface elements these platforms
draw over the picture - the bottom caption and button row on Reels, the
action rail on the right, the progress bar on a YouTube player. They are
pragmatic defaults, not published platform specs, and every one of them can
be overridden from the command line.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Dict, List

__all__ = ["Preset", "PRESETS", "get_preset", "preset_for_size", "preset_names"]


@dataclass(frozen=True)
class Preset:
    """Safe margins and caption metrics for one frame shape."""

    name: str
    width: int
    height: int
    margin_left: int
    margin_right: int
    margin_top: int
    margin_bottom: int
    em_px: int
    max_lines: int
    outline: int = 4
    shadow: int = 2
    description: str = ""

    # -- derived ------------------------------------------------------------

    @property
    def max_text_width(self) -> int:
        return self.width - self.margin_left - self.margin_right

    @property
    def aspect(self) -> float:
        return self.width / self.height

    def scaled_to(self, width: int, height: int) -> "Preset":
        """The same preset applied to a different frame size."""
        if width == self.width and height == self.height:
            return self
        scale = min(width / self.width, height / self.height)

        def px(value: int) -> int:
            return max(1, int(round(value * scale)))

        return replace(
            self,
            name="%s@%dx%d" % (self.name, width, height),
            width=width,
            height=height,
            margin_left=px(self.margin_left),
            margin_right=px(self.margin_right),
            margin_top=px(self.margin_top),
            margin_bottom=px(self.margin_bottom),
            em_px=px(self.em_px),
            outline=max(1, px(self.outline)),
            shadow=px(self.shadow) if self.shadow else 0,
        )

    def describe(self) -> str:
        return "%dx%d  margins L%d R%d T%d B%d  text %dpx  %d lines" % (
            self.width,
            self.height,
            self.margin_left,
            self.margin_right,
            self.margin_top,
            self.margin_bottom,
            self.em_px,
            self.max_lines,
        )


PRESETS: Dict[str, Preset] = {
    "reels": Preset(
        name="reels",
        width=1080,
        height=1920,
        margin_left=84,
        margin_right=148,
        margin_top=200,
        margin_bottom=380,
        em_px=64,
        max_lines=3,
        outline=4,
        shadow=2,
        description="vertical 9:16 - Reels, TikTok, Shorts",
    ),
    "feed": Preset(
        name="feed",
        width=1080,
        height=1350,
        margin_left=72,
        margin_right=72,
        margin_top=140,
        margin_bottom=220,
        em_px=56,
        max_lines=3,
        outline=4,
        shadow=2,
        description="portrait 4:5 - Instagram feed",
    ),
    "square": Preset(
        name="square",
        width=1080,
        height=1080,
        margin_left=72,
        margin_right=72,
        margin_top=120,
        margin_bottom=150,
        em_px=54,
        max_lines=2,
        outline=3,
        shadow=2,
        description="square 1:1 - feed post, carousel",
    ),
    "wide": Preset(
        name="wide",
        width=1920,
        height=1080,
        margin_left=120,
        margin_right=120,
        margin_top=60,
        margin_bottom=96,
        em_px=52,
        max_lines=2,
        outline=3,
        shadow=2,
        description="landscape 16:9 - YouTube, Vimeo",
    ),
}

_ALIASES = {
    "tiktok": "reels",
    "shorts": "reels",
    "story": "reels",
    "instagram": "feed",
    "ig": "feed",
    "4x5": "feed",
    "1x1": "square",
    "youtube": "wide",
    "16x9": "wide",
    "landscape": "wide",
    "portrait": "reels",
    "vertical": "reels",
}


def preset_names() -> List[str]:
    return list(PRESETS)


def get_preset(name: str) -> Preset:
    key = name.strip().lower()
    key = _ALIASES.get(key, key)
    if key not in PRESETS:
        raise KeyError(
            "unknown preset %r; choose from %s" % (name, ", ".join(PRESETS))
        )
    return PRESETS[key]


def preset_for_size(width: int, height: int) -> Preset:
    """The preset whose shape is closest to this frame, scaled to it."""
    aspect = width / height
    best = min(PRESETS.values(), key=lambda p: abs(p.aspect - aspect))
    return best.scaled_to(width, height)
