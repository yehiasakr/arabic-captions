"""sutur (سطور) - captions that fit, for ffmpeg. Arabic first, any script.

Breaks text into lines that fit a real frame, writes an ASS subtitle file that
libass can shape and burn, and calls ffmpeg for you. Each caption is set in the
face its own script asks for, with its own base direction, so one file can hold
Arabic, Hebrew, Devanagari and Latin captions at one size.

    >>> from sutur import wrap, Measurer
    >>> m = Measurer("Noto Sans Arabic", font_size=62)
    >>> wrap("نص عربي طويل بعض الشيء", m, max_width=800)
"""

from .fonts import Face, FontError, load_face, load_default_face, resolve_font
from .widths import Measurer, MeasurerChooser, estimate_width
from .breaks import wrap, wrap_report, WrapResult, tokenize, break_unspaced
from .presets import Preset, PRESETS, preset_for_size, get_preset
from .ass import AssDocument, Style, ass_time, escape_text
from .scripts import caption_script, script_name, scripts_in
from .subtitles import (
    CaptionEvent,
    Cue,
    SubtitleError,
    build_events,
    build_scripted_events,
    parse_srt,
    parse_subtitles,
    parse_vtt,
    text_to_cues,
)
from .burn import burn, probe_size

__version__ = "2.4.2"

__all__ = [
    "Face",
    "FontError",
    "load_face",
    "load_default_face",
    "resolve_font",
    "Measurer",
    "MeasurerChooser",
    "estimate_width",
    "wrap",
    "wrap_report",
    "WrapResult",
    "tokenize",
    "break_unspaced",
    "caption_script",
    "script_name",
    "scripts_in",
    "Preset",
    "PRESETS",
    "preset_for_size",
    "get_preset",
    "AssDocument",
    "Style",
    "ass_time",
    "escape_text",
    "Cue",
    "CaptionEvent",
    "SubtitleError",
    "parse_subtitles",
    "parse_srt",
    "parse_vtt",
    "text_to_cues",
    "build_events",
    "build_scripted_events",
    "burn",
    "probe_size",
    "__version__",
]
