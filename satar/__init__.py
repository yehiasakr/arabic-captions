"""satar (سطر) - Arabic captions that fit, for ffmpeg.

Breaks Arabic text into lines that fit a real frame, writes an ASS subtitle
file that libass can shape and burn, and calls ffmpeg for you.

    >>> from satar import wrap, Measurer
    >>> m = Measurer("Noto Sans Arabic", font_size=62)
    >>> wrap("نص عربي طويل بعض الشيء", m, max_width=800)
"""

from .fonts import Face, FontError, load_face, resolve_font
from .widths import Measurer, estimate_width
from .breaks import wrap, wrap_report, WrapResult, tokenize
from .presets import Preset, PRESETS, preset_for_size, get_preset
from .ass import AssDocument, Style, ass_time, escape_text
from .subtitles import (
    Cue,
    SubtitleError,
    build_events,
    parse_srt,
    parse_subtitles,
    parse_vtt,
    text_to_cues,
)
from .burn import burn, probe_size

__version__ = "0.1.6"

__all__ = [
    "Face",
    "FontError",
    "load_face",
    "resolve_font",
    "Measurer",
    "estimate_width",
    "wrap",
    "wrap_report",
    "WrapResult",
    "tokenize",
    "Preset",
    "PRESETS",
    "preset_for_size",
    "get_preset",
    "AssDocument",
    "Style",
    "ass_time",
    "escape_text",
    "Cue",
    "SubtitleError",
    "parse_subtitles",
    "parse_srt",
    "parse_vtt",
    "text_to_cues",
    "build_events",
    "burn",
    "probe_size",
    "__version__",
]
