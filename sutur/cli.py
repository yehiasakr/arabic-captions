"""Command line: sutur break | build | burn | presets | fonts."""

from __future__ import annotations

import argparse
import json
import os
import sys
import unicodedata
from typing import Optional, Sequence, Tuple

from . import __version__
from .ass import ALIGN, AssDocument, Style, ass_time, colour
from .breaks import has_rtl, is_rtl, text_direction, wrap_report
from .burn import FfmpegError, burn as burn_video, probe_size
from .fonts import DEFAULT_FAMILIES, FontError, list_arabic_fonts, load_face, load_default_face
from .presets import PRESETS, get_preset, preset_for_size
from .scripts import caption_script, needs_dictionary, script_name
from .subtitles import build_scripted_events, parse_srt, parse_subtitles, text_to_cues
from .transcribe import (
    DEFAULT_MODEL,
    MODEL_SIZES,
    TranscribeError,
    language_name,
    segments_to_cues,
    transcribe,
    write_srt,
)
from .docx import write_docx
from .translate import (
    TermGlossary,
    TranslateError,
    ensure_pair,
    load_terms,
    translate_cues,
)
from .widths import Measurer, MeasurerChooser, have_exact_backend

__all__ = ["main", "build_parser"]


def _parse_size(value: str) -> Tuple[int, int]:
    text = value.lower().replace("*", "x").replace("×", "x")
    parts = text.split("x")
    if len(parts) != 2 or not all(p.strip().isdigit() for p in parts):
        raise argparse.ArgumentTypeError("size must look like 1080x1920")
    width, height = int(parts[0]), int(parts[1])
    if width <= 0 or height <= 0:
        raise argparse.ArgumentTypeError("size must be positive")
    return width, height


def _add_layout_options(parser: argparse.ArgumentParser) -> None:
    group = parser.add_argument_group("frame")
    group.add_argument(
        "-p",
        "--preset",
        help="frame preset: %s (default: chosen from the size)" % ", ".join(PRESETS),
    )
    group.add_argument(
        "-s",
        "--size",
        type=_parse_size,
        help="frame size as WxH, e.g. 1080x1920",
    )
    group.add_argument(
        "--font-size",
        type=int,
        help="caption text size in pixels, as drawn (default: from the preset)",
    )
    group.add_argument(
        "--max-lines", type=int, help="most lines one caption may use"
    )
    group.add_argument("--margin-bottom", type=int, help="distance from the bottom edge")
    group.add_argument("--margin-left", type=int)
    group.add_argument("--margin-right", type=int)
    group.add_argument(
        "--align",
        choices=sorted(ALIGN),
        default="bottom-center",
        help="where the caption block sits (default: bottom-center)",
    )


def _add_font_options(parser: argparse.ArgumentParser) -> None:
    group = parser.add_argument_group("font")
    group.add_argument(
        "-f",
        "--font",
        default=None,
        help="font family installed on this machine (default: one face per "
        "caption, chosen from the caption's own script)",
    )
    group.add_argument(
        "--font-file",
        help="path to a .ttf/.otf to use instead of a family name",
    )
    group.add_argument("--no-bold", action="store_true", help="use the regular weight")
    group.add_argument(
        "--backend",
        choices=("auto", "pil", "estimate"),
        default="auto",
        help="width measurement: exact (pil) or estimated (default: auto)",
    )
    group.add_argument(
        "--fallback-size",
        choices=("raw", "match"),
        default="match",
        help="when the font lacks a glyph (Latin, %%): pin that run to the "
        "caption's size with inline overrides (match, default), or leave its "
        "size to libass (raw). Pinning is what keeps a borrowed %% or a Latin "
        "name at the size of the line around it. raw is the way out on a "
        "libass build that lays a pinned line out backwards",
    )


def _add_style_options(parser: argparse.ArgumentParser) -> None:
    group = parser.add_argument_group("style")
    group.add_argument("--color", default="#FFFFFF", help="text colour (default #FFFFFF)")
    group.add_argument(
        "--outline-color", default="#000000", help="outline colour (default #000000)"
    )
    group.add_argument("--outline", type=float, help="outline width in pixels")
    group.add_argument("--shadow", type=float, help="shadow offset in pixels")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="sutur",
        description="Captions that fit: measured line breaks, ASS subtitles, and a "
        "one-command burn through ffmpeg. Arabic first, any script that has a font.",
    )
    parser.add_argument("--version", action="version", version="sutur %s" % __version__)
    sub = parser.add_subparsers(dest="command", required=True)

    breaker = sub.add_parser("break", help="wrap text and show the lines")
    breaker.add_argument("text", nargs="*", help="the text to wrap (or use --file)")
    breaker.add_argument("--file", help="read the text from a file")
    _add_layout_options(breaker)
    _add_font_options(breaker)
    breaker.add_argument("--json", action="store_true", help="machine-readable output")

    builder = sub.add_parser("build", help="write an ASS subtitle file")
    builder.add_argument("input", help="a .txt, .srt or .vtt file")
    builder.add_argument("-o", "--output", required=True, help="where to write the .ass")
    builder.add_argument(
        "--duration",
        type=float,
        help="seconds to spread plain text across (needed for .txt input)",
    )
    _add_layout_options(builder)
    _add_font_options(builder)
    _add_style_options(builder)
    builder.add_argument("--title", default="sutur captions", help="ASS title")
    builder.add_argument("--json", action="store_true")

    burner = sub.add_parser("burn", help="burn captions into a video with ffmpeg")
    burner.add_argument("video", help="the input video")
    burner.add_argument("-o", "--output", required=True, help="the captioned video")
    source = burner.add_mutually_exclusive_group(required=True)
    source.add_argument("--text", help="plain text file; timed across the video")
    source.add_argument("--subs", help="an .srt or .vtt file")
    source.add_argument("--ass", help="an .ass file to burn as it is")
    burner.add_argument(
        "--ass-out",
        help="where to write the generated .ass (default: next to the output)",
    )
    burner.add_argument("--crf", type=int, default=20, help="x264 quality (default 20)")
    burner.add_argument(
        "--speed", default="medium", help="x264 preset: ultrafast..veryslow"
    )
    burner.add_argument(
        "--no-audio", action="store_true", help="drop the audio track"
    )
    burner.add_argument(
        "--dry-run", action="store_true", help="print the ffmpeg command, run nothing"
    )
    _add_layout_options(burner)
    _add_font_options(burner)
    _add_style_options(burner)
    burner.add_argument("--json", action="store_true")

    transcriber = sub.add_parser(
        "transcribe", help="transcribe a video or audio file, locally, into subtitles"
    )
    transcriber.add_argument("video", help="the video or audio file to transcribe")
    transcriber.add_argument("-o", "--output", required=True, help="where to write the .srt")
    transcriber.add_argument(
        "--lang",
        default=None,
        help="language code to force (ar, en, fr, ...); default: detected",
    )
    transcriber.add_argument(
        "--model",
        default=DEFAULT_MODEL,
        help="Whisper model: %s (default %s, about %s to download)"
        % (
            ", ".join(MODEL_SIZES),
            DEFAULT_MODEL,
            MODEL_SIZES[DEFAULT_MODEL],
        ),
    )
    transcriber.add_argument(
        "--docx", default=None, help="also write a Word file of the speech with timecodes"
    )
    transcriber.add_argument("--title", default="", help="heading for the Word file")
    _add_layout_options(transcriber)
    _add_font_options(transcriber)
    transcriber.add_argument("--json", action="store_true")

    translator = sub.add_parser(
        "translate", help="translate a subtitle file, locally, into another language"
    )
    translator.add_argument("subs", help="the .srt to translate")
    translator.add_argument("-o", "--output", required=True, help="where to write the translation")
    translator.add_argument(
        "--from", dest="source", default="ar", help="source language code (default ar)"
    )
    translator.add_argument("--to", dest="target", required=True, help="target language code")
    translator.add_argument(
        "--docx",
        default=None,
        help="also write a Word file with the original and the translation side by side",
    )
    translator.add_argument("--title", default="", help="heading for the Word file")
    translator.add_argument(
        "--terms",
        default=None,
        help="a file of 'source = target' pairs, applied to every cue "
        "(names, places, phrases that must not be guessed at)",
    )
    translator.add_argument(
        "--no-download",
        action="store_true",
        help="never fetch a language package; fail if it is not already installed",
    )
    _add_layout_options(translator)
    _add_font_options(translator)
    translator.add_argument("--json", action="store_true")

    page = sub.add_parser(
        "ui", help="open a local page for the whole chain: video in, subtitles and Word out"
    )
    page.add_argument("--port", type=int, default=8765, help="port on this computer (default 8765)")
    page.add_argument(
        "--no-browser", action="store_true", help="start the server without opening a browser"
    )

    sub.add_parser("presets", help="list the frame presets")
    fonts = sub.add_parser("fonts", help="list the fonts installed here")
    fonts.add_argument("--json", action="store_true")
    return parser


# --------------------------------------------------------------------------
# shared plumbing
# --------------------------------------------------------------------------


def _layout(args: argparse.Namespace, frame: Optional[Tuple[int, int]] = None):
    """Pick a preset, apply the frame size, then the user's overrides."""
    width, height = frame or args.size or (0, 0)
    if args.preset:
        base = get_preset(args.preset)
        preset = base.scaled_to(width, height) if width and height else base
    elif width and height:
        preset = preset_for_size(width, height)
    else:
        preset = PRESETS["reels"]
        width, height = preset.width, preset.height

    overrides = {}
    if args.font_size:
        overrides["em_px"] = args.font_size
    if args.max_lines:
        overrides["max_lines"] = args.max_lines
    if args.margin_bottom is not None:
        overrides["margin_bottom"] = args.margin_bottom
    if args.margin_left is not None:
        overrides["margin_left"] = args.margin_left
    if args.margin_right is not None:
        overrides["margin_right"] = args.margin_right
    if overrides:
        from dataclasses import replace

        preset = replace(preset, **overrides)
    return preset


def _chooser(args: argparse.Namespace, preset) -> MeasurerChooser:
    """A face per caption, unless the user pinned one."""
    return MeasurerChooser(
        preset.em_px,
        bold=not args.no_bold,
        backend=args.backend,
        family=args.font,
        font_file=args.font_file,
        fallback_matched=getattr(args, "fallback_size", "match") == "match",
    )


def _measurer(args: argparse.Namespace, preset, text: str = "") -> Measurer:
    """One measurer for one text: the `break` command, and single-line work."""
    return _chooser(args, preset).measurer_for(text)


def _resolve_alignment(align: str, text: str) -> str:
    """Swap left and right when the text reads the other way.

    libass takes the paragraph direction from the alignment, so a left-aligned
    Arabic line is laid out left to right and reads backwards. "Left" for an
    Arabic caption means the end of the line, which is the right edge.
    """
    if not text:
        return align
    if "-left" in align and has_rtl(text):
        return align.replace("-left", "-right")
    if "-right" in align and not is_rtl(text):
        return align.replace("-right", "-left")
    return align


def _cue_alignment(align: str, direction: str) -> str:
    """The alignment for one caption, from that caption's own direction."""
    if direction == "rtl" and "-left" in align:
        return align.replace("-left", "-right")
    if direction == "ltr" and "-right" in align:
        return align.replace("-right", "-left")
    return align


def _style_alignment(args: argparse.Namespace, text: str = "") -> str:
    """The alignment the style carries, from the file as a whole."""
    return _resolve_alignment(args.align, text)


def _event_override(args: argparse.Namespace, style_align: str, direction: str) -> Optional[str]:
    """``\\an`` for a caption that sits on the other side from the style."""
    align = _cue_alignment(args.align, direction)
    if align == style_align:
        return None
    return "\\an%d" % ALIGN[align]


def _style(
    args: argparse.Namespace,
    preset,
    measurer: Measurer,
    text: str = "",
    align_name: Optional[str] = None,
) -> Style:
    alignment = ALIGN[align_name or _style_alignment(args, text)]
    return Style(
        font_name=measurer.face.family,
        font_size=measurer.ass_font_size,
        primary_colour=colour(args.color),
        outline_colour=colour(args.outline_color),
        bold=not args.no_bold,
        outline=preset.outline if args.outline is None else args.outline,
        shadow=preset.shadow if args.shadow is None else args.shadow,
        alignment=alignment,
        margin_l=preset.margin_left,
        margin_r=preset.margin_right,
        margin_v=preset.margin_bottom,
    )


def _warn(message: str) -> None:
    sys.stderr.write("sutur: %s\n" % message)


def _read(path: str) -> str:
    with open(path, "r", encoding="utf-8-sig") as handle:
        return handle.read()


#: Most per-cue glyph warnings to print before summarising the rest.
_MAX_CUE_WARNINGS = 20


def _cue_units(cues: Sequence) -> list:
    """``(label, text, meta)`` for every cue, for per-cue font reporting."""
    return [
        (
            "cue %d at %s" % (index, ass_time(cue.start)),
            cue.text,
            {"cue": index, "start": ass_time(cue.start)},
        )
        for index, cue in enumerate(cues, 1)
    ]


def _borrowed_characters(measurer: Measurer, text: str) -> list:
    """Characters the caption face borrows, worth a warning.

    Letters, digits and anything outside ASCII are worth a warning: a borrowed
    Latin word, or an emoji, is a different size and a different shape. A
    borrowed ASCII comma or percent sign is neither, and warning about one on
    every cue would train people to ignore the warning.
    """
    return [
        char
        for char in measurer.face.missing(text)
        if unicodedata.category(char)[0] in ("L", "N") or not char.isascii()
    ]


def _report_font(measurer: Measurer, units, warn_backend: bool = True, summary: bool = True) -> list:
    """Say which captions will be drawn in a borrowed glyph, cue by cue.

    A caption font with no Latin (Noto Sans Arabic is the usual one) makes
    libass borrow a glyph from another face and size that face by its own
    metrics, so the run comes out at a different size from the rest of the
    line. The warning used to be one line for the whole file, which cannot say
    which caption it lands on; on a 320-cue file it named no cue at all. Each
    cue now gets its own line, and the same list goes into ``--json``.
    """
    if warn_backend and measurer.backend != "pil":
        _warn(
            "measuring with estimated widths (Pillow with Raqm not available); "
            "line breaks may be up to ~15% off"
        )
    borrowed = []
    for label, text, meta in units:
        substituted = _borrowed_characters(measurer, text)
        if substituted:
            entry = {"characters": substituted}
            entry.update(meta or {})
            borrowed.append(entry)
            if len(borrowed) <= _MAX_CUE_WARNINGS:
                _warn(
                    "%s borrows %d character(s) from another font: %s"
                    % (
                        label,
                        len(substituted),
                        " ".join(repr(ch) for ch in substituted[:12]),
                    )
                )
        uncovered = measurer.missing_glyphs(text)
        if uncovered:
            _warn(
                "%s: no installed font covers %s; ffmpeg will draw empty boxes for them"
                % (label, " ".join(repr(ch) for ch in uncovered[:12]))
            )
    if summary:
        if len(borrowed) > _MAX_CUE_WARNINGS:
            _warn(
                "%d more cue(s) borrow glyphs; the first %d are listed above"
                % (len(borrowed) - _MAX_CUE_WARNINGS, _MAX_CUE_WARNINGS)
            )
        if borrowed:
            _warn(
                "%s has no glyph for those characters, so they are drawn from "
                "another face at a size sutur does not control: %d of %d cue(s) "
                "carry at least one. A face that covers both scripts avoids it; "
                "--font takes a family name, or run: sutur fonts"
                % (measurer.face.family, len(borrowed), len(units))
            )
    return borrowed


def _report_events(events) -> list:
    """The same warnings, for a file whose captions may be in several faces."""
    borrowed: list = []
    per_face = {}
    totals = {}
    warned_backend = set()
    for event in events:
        measurer = event.measurer
        if measurer is None:  # pragma: no cover - defensive
            continue
        if id(measurer) not in warned_backend:
            warned_backend.add(id(measurer))
            if measurer.backend != "pil":
                _warn(
                    "measuring with estimated widths (Pillow with Raqm not "
                    "available); line breaks may be up to ~15% off"
                )
        label = "cue at %s (%s)" % (ass_time(event.start), measurer.face.family)
        totals[measurer.face.family] = totals.get(measurer.face.family, 0) + 1
        substituted = _borrowed_characters(measurer, event.text)
        if substituted:
            borrowed.append(
                {
                    "characters": substituted,
                    "start": ass_time(event.start),
                    "font": measurer.face.family,
                }
            )
            per_face[measurer.face.family] = per_face.get(measurer.face.family, 0) + 1
            if len(borrowed) <= _MAX_CUE_WARNINGS:
                _warn(
                    "%s borrows %d character(s) from another font: %s"
                    % (
                        label,
                        len(substituted),
                        " ".join(repr(ch) for ch in substituted[:12]),
                    )
                )
        uncovered = measurer.missing_glyphs(event.text)
        if uncovered:
            _warn(
                "%s: no installed font covers %s; ffmpeg will draw empty boxes for them"
                % (label, " ".join(repr(ch) for ch in uncovered[:12]))
            )
    if len(borrowed) > _MAX_CUE_WARNINGS:
        _warn(
            "%d more caption(s) borrow glyphs; the first %d are listed above"
            % (len(borrowed) - _MAX_CUE_WARNINGS, _MAX_CUE_WARNINGS)
        )
    for family, count in sorted(per_face.items()):
        _warn(
            "%s has no glyph for those characters, so they are drawn from "
            "another face at a size sutur does not control: %d of %d "
            "caption(s) carry at least one. A face that covers both scripts "
            "avoids it; --font takes a family name, or run: sutur fonts"
            % (family, count, totals.get(family, count))
        )
    return borrowed


def _warn_unsupported_scripts(units) -> None:
    """Say so when the text needs a word break sutur cannot make."""
    warned = set()
    for _label, text, _meta in units:
        script = caption_script(text)
        if script in warned:
            continue
        if needs_dictionary(script):
            warned.add(script)
            _warn(
                "%s has no spaces between words, so its lines are broken "
                "between characters and a word can be cut. 2.0.0 does not "
                "ship %s word breaking: it needs a dictionary or ICU"
                % (script_name(script), script_name(script))
            )


def _caption_summary(events) -> list:
    """One entry per caption: what it says, its direction and its face."""
    return [
        {
            "start": ass_time(event.start),
            "direction": event.direction,
            "font": event.measurer.face.family if event.measurer else None,
            "text": event.text,
        }
        for event in events
    ]


# --------------------------------------------------------------------------
# commands
# --------------------------------------------------------------------------


def _cmd_break(args: argparse.Namespace) -> int:
    if args.file:
        text = _read(args.file)
    elif args.text:
        text = " ".join(args.text)
    else:
        text = sys.stdin.read()
    if not text.strip():
        _warn("nothing to wrap")
        return 2

    preset = _layout(args)
    measurer = _measurer(args, preset, text)
    result = wrap_report(text, measurer, preset.max_text_width)
    borrowed = _report_font(measurer, [("this text", text, None)])

    if args.json:
        payload = {
            "preset": preset.name,
            "frame": [preset.width, preset.height],
            "max_width": preset.max_text_width,
            "em_px": preset.em_px,
            "direction": text_direction(text),
            "script": caption_script(text),
            "measurer": measurer.describe(),
            "lines": [
                {"text": line, "width": round(width, 1)}
                for line, width in zip(result.lines, result.widths)
            ],
            "notes": result.notes,
            "borrowed": borrowed,
        }
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return 0

    for line, width in zip(result.lines, result.widths):
        print(line)
        print("   %.0f / %d px" % (width, preset.max_text_width))
    for note in result.notes:
        _warn(note)
    return 0


def _cmd_build(args: argparse.Namespace) -> int:
    if not os.path.exists(args.input):
        _warn("no such file: %s" % args.input)
        return 2

    content = _read(args.input)
    if not content.strip():
        _warn("%s is empty: there is no text to caption" % args.input)
        return 2
    preset = _layout(args)
    suffix = os.path.splitext(args.input)[1].lower()

    if suffix in (".ass", ".ssa"):
        _warn("%s is already an ASS file; burn it with: sutur burn VIDEO --ass %s" % (args.input, args.input))
        return 2
    chooser = _chooser(args, preset)
    if suffix in (".srt", ".vtt"):
        cues = parse_subtitles(content)
    else:
        if not args.duration:
            _warn("plain text needs --duration SECONDS to place the captions")
            return 2
        cues = text_to_cues(
            content,
            args.duration,
            chooser.measurer_for(content),
            preset.max_text_width,
            max_lines=preset.max_lines,
        )
    if not cues:
        _warn("no cues found in %s" % args.input)
        return 2

    _report_splits(cues, chooser, preset)
    dominant = chooser.dominant_face([cue.text for cue in cues])
    chooser.set_document_face(dominant)
    events = build_scripted_events(cues, chooser, preset.max_text_width, preset.max_lines)
    borrowed = _report_events(events)
    _warn_unsupported_scripts(_cue_units(cues))

    align_name = _style_alignment(args, content)
    document = AssDocument(
        width=preset.width,
        height=preset.height,
        style=_style(args, preset, chooser.measurer_for_face(dominant), content, align_name),
        title=args.title,
        generator="sutur %s" % __version__,
    )
    for event in events:
        document.add_lines(
            event.start,
            event.end,
            event.lines,
            formatter=lambda line, m=event.measurer, d=event.direction: m.ass_text(
                line, direction=d
            ),
            override=_event_override(args, align_name, event.direction),
        )
    document.write(args.output)

    if args.json:
        print(
            json.dumps(
                {
                    "output": args.output,
                    "cues": len(events),
                    "preset": preset.name,
                    "frame": [preset.width, preset.height],
                    "font": dominant.family,
                    "fonts": sorted({entry["font"] for entry in _caption_summary(events)}),
                    "captions": _caption_summary(events),
                    "borrowed": borrowed,
                },
                ensure_ascii=False,
                indent=2,
            )
        )
    else:
        print(
            "%s: %d captions, %dx%d, %s %dpx"
            % (
                args.output,
                len(events),
                preset.width,
                preset.height,
                dominant.family,
                preset.em_px,
            )
        )
        families = sorted({entry["font"] for entry in _caption_summary(events)})
        if len(families) > 1:
            print("faces used: %s" % ", ".join(families))
    return 0


def _cmd_burn(args: argparse.Namespace) -> int:
    if not os.path.exists(args.video):
        _warn("no such video: %s" % args.video)
        return 2

    width, height, duration = probe_size(args.video)
    target = args.size
    preset = _layout(args, frame=target or (width, height))
    source_text = ""
    if not args.ass and (args.text or args.subs):
        path = args.text or args.subs
        if os.path.exists(path):
            source_text = _read(path)
    chooser = _chooser(args, preset)
    borrowed = []
    events = None

    if args.ass:
        ass_path = args.ass
        if not os.path.exists(ass_path):
            _warn("no such file: %s" % ass_path)
            return 2
    else:
        source = args.text or args.subs
        if not os.path.exists(source):
            _warn("no such file: %s" % source)
            return 2
        content = _read(source)
        if not content.strip():
            _warn("%s is empty: there is no text to caption" % source)
            return 2
        if args.text:
            cues = text_to_cues(
                content,
                duration,
                chooser.measurer_for(content),
                preset.max_text_width,
                max_lines=preset.max_lines,
            )
        else:
            cues = parse_subtitles(content)
        if not cues:
            _warn("no captions found in %s" % source)
            return 2
        _report_splits(cues, chooser, preset)
        dominant = chooser.dominant_face([cue.text for cue in cues])
        chooser.set_document_face(dominant)
        events = build_scripted_events(cues, chooser, preset.max_text_width, preset.max_lines)
        borrowed = _report_events(events)
        _warn_unsupported_scripts(_cue_units(cues))

        align_name = _style_alignment(args, content)
        ass_path = args.ass_out or os.path.splitext(args.output)[0] + ".ass"
        document = AssDocument(
            width=preset.width,
            height=preset.height,
            style=_style(args, preset, chooser.measurer_for_face(dominant), content, align_name),
            title=os.path.basename(args.video),
            generator="sutur %s" % __version__,
        )
        for event in events:
            document.add_lines(
                event.start,
                event.end,
                event.lines,
                formatter=lambda line, m=event.measurer, d=event.direction: m.ass_text(
                    line, direction=d
                ),
                override=_event_override(args, align_name, event.direction),
            )
        document.write(ass_path)

    fixed = chooser.fixed_face
    fonts_dir = os.path.dirname(os.path.abspath(fixed.path)) if (args.font_file and fixed) else None
    result = burn_video(
        args.video,
        ass_path,
        args.output,
        crf=args.crf,
        preset=args.speed,
        fonts_dir=fonts_dir,
        scale_to=target,
        audio="none" if args.no_audio else "copy",
        dry_run=args.dry_run,
    )

    if args.json:
        print(
            json.dumps(
                {
                    "output": args.output,
                    "ass": ass_path,
                    "cues": len(events) if events is not None else None,
                    "frame": [preset.width, preset.height],
                    "source_frame": [width, height],
                    "command": result.command,
                    "dry_run": args.dry_run,
                    "captions": _caption_summary(events or []),
                    "borrowed": borrowed,
                },
                ensure_ascii=False,
                indent=2,
            )
        )
    elif args.dry_run:
        print(" ".join(result.command))
    else:
        print("%s: %d captions burned, %dx%d" % (args.output, len(events or []), preset.width, preset.height))
        print("subtitle file kept at %s" % ass_path)
    return 0


def _count_over_long(cues, chooser, preset) -> int:
    """How many cues the frame cannot hold in one go, so they will be split."""
    from .breaks import normalize, wrap_report

    count = 0
    for cue in cues:
        text = normalize(cue.text).strip()
        if not text:
            continue
        measurer = chooser.measurer_for(text)
        if len(wrap_report(text, measurer, preset.max_text_width).lines) > preset.max_lines:
            count += 1
    return count


def _report_splits(cues, chooser, preset) -> None:
    count = _count_over_long(cues, chooser, preset)
    if count:
        _warn(
            "%d of %d cues need more than %d lines; each is split into consecutive "
            "cues over its own span, so no text is lost and the timing is kept"
            % (count, len(cues), preset.max_lines)
        )


def _cmd_transcribe(args: argparse.Namespace) -> int:
    if not os.path.exists(args.video):
        _warn("no such file: %s" % args.video)
        return 2
    preset = _layout(args)
    if args.model not in MODEL_SIZES:
        _warn(
            "%s is not a model satur knows; the sizes it can name are %s"
            % (args.model, ", ".join(MODEL_SIZES))
        )
    _warn(
        "transcribing %s with Whisper %s on the CPU (the model downloads once, "
        "about %s)" % (args.video, args.model, MODEL_SIZES.get(args.model, "?"))
    )
    transcript = transcribe(
        args.video,
        model=args.model,
        language=args.lang,
        on_progress=lambda message: _warn(message) if isinstance(message, str) else None,
    )
    if not transcript.segments:
        _warn("no speech found in %s" % args.video)
        return 2

    chooser = _chooser(args, preset)
    cues = segments_to_cues(
        transcript,
        chooser.measurer_for,
        preset.max_text_width,
        preset.max_lines,
    )
    if not cues:
        _warn("the transcription came back empty")
        return 2
    write_srt(cues, args.output)

    docx_path = None
    if args.docx:
        from .scripts import is_rtl_script, caption_script

        script = caption_script(transcript.text())
        write_docx(
            cues,
            args.docx,
            title=args.title or os.path.basename(args.video),
            language=language_name(transcript.language),
            right_to_left=is_rtl_script(script),
        )
        docx_path = args.docx

    if args.json:
        print(
            json.dumps(
                {
                    "output": args.output,
                    "docx": docx_path,
                    "language": transcript.language,
                    "language_probability": round(transcript.language_probability, 3),
                    "model": transcript.model,
                    "duration": round(transcript.duration, 2),
                    "segments": len(transcript.segments),
                    "cues": len(cues),
                    "frame": [preset.width, preset.height],
                    "max_width": preset.max_text_width,
                },
                ensure_ascii=False,
                indent=2,
            )
        )
    else:
        print(
            "%s: %d cues, %s (%s), %s %s"
            % (
                args.output,
                len(cues),
                transcript.language or "language not detected",
                "%.0f%%" % (transcript.language_probability * 100),
                transcript.model,
                "%.1fs of audio" % transcript.duration if transcript.duration else "",
            )
        )
        if docx_path:
            print("Word file: %s" % docx_path)
    return 0


def _cmd_translate(args: argparse.Namespace) -> int:
    if not os.path.exists(args.subs):
        _warn("no such file: %s" % args.subs)
        return 2
    with open(args.subs, encoding="utf-8") as handle:
        cues = parse_srt(handle.read())
    if not cues:
        _warn("%s has no cues" % args.subs)
        return 2
    preset = _layout(args)

    glossary = None
    if args.terms:
        if not os.path.exists(args.terms):
            _warn("no such terms file: %s" % args.terms)
            return 2
        glossary = TermGlossary(load_terms(args.terms))
        _warn("%d term(s) from %s" % (len(glossary.terms), args.terms))

    ensure_pair(args.source, args.target, allow_download=not args.no_download, on_progress=_warn)
    chooser = _chooser(args, preset)
    translated, translated_texts, splits = translate_cues(
        cues,
        args.source,
        args.target,
        chooser.measurer_for,
        preset.max_text_width,
        preset.max_lines,
        glossary=glossary,
    )
    write_srt(translated, args.output)

    docx_path = None
    if args.docx:
        from .scripts import is_rtl_script, caption_script

        original_script = caption_script(" ".join(" ".join(cue.lines) for cue in cues))
        write_docx(
            cues,
            args.docx,
            title=args.title or os.path.basename(args.subs),
            language=language_name(args.source),
            target_language=language_name(args.target),
            translations=[[text] for text in translated_texts],
            right_to_left=is_rtl_script(original_script),
        )
        docx_path = args.docx

    if splits:
        _warn(
            "%d of %d translated cues needed more than %d lines; each was split "
            "into consecutive cues over the same time span, so no text is lost "
            "and the timing is kept"
            % (splits, len(cues), preset.max_lines)
        )
    if args.json:
        print(
            json.dumps(
                {
                    "output": args.output,
                    "docx": docx_path,
                    "source": args.source,
                    "target": args.target,
                    "cues": len(translated),
                    "split": splits,
                    "terms": len(glossary.terms) if glossary else 0,
                    "frame": [preset.width, preset.height],
                },
                ensure_ascii=False,
                indent=2,
            )
        )
    else:
        print(
            "%s: %d cues, %s to %s%s"
            % (
                args.output,
                len(translated),
                args.source,
                args.target,
                "" if not splits else ", %d split over %d lines" % (splits, preset.max_lines),
            )
        )
        if docx_path:
            print("Word file: %s" % docx_path)
    return 0


def _cmd_ui(args: argparse.Namespace) -> int:
    from .ui import serve

    serve(port=args.port, open_browser=not args.no_browser)
    return 0


def _cmd_presets(_args: argparse.Namespace) -> int:
    print("%-8s %-11s %s" % ("NAME", "FRAME", "SAFE AREA"))
    for preset in PRESETS.values():
        print("%-8s %-11s %s" % (preset.name, "%dx%d" % (preset.width, preset.height), preset.describe()))
        print("         %s" % preset.description)
    return 0


def _cmd_fonts(args: argparse.Namespace) -> int:
    families = list_arabic_fonts()
    if args.json:
        print(json.dumps({"arabic_fonts": families, "exact_widths": have_exact_backend()}, ensure_ascii=False, indent=2))
        return 0
    if not families:
        _warn("no Arabic fonts found with fontconfig (fc-list); pass --font-file instead")
        return 1
    for family in families:
        print(family)
    return 0


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        if args.command == "break":
            return _cmd_break(args)
        if args.command == "build":
            return _cmd_build(args)
        if args.command == "burn":
            return _cmd_burn(args)
        if args.command == "transcribe":
            return _cmd_transcribe(args)
        if args.command == "translate":
            return _cmd_translate(args)
        if args.command == "ui":
            return _cmd_ui(args)
        if args.command == "presets":
            return _cmd_presets(args)
        if args.command == "fonts":
            return _cmd_fonts(args)
    except FontError as exc:
        _warn(str(exc))
        return 3
    except FfmpegError as exc:
        _warn(str(exc))
        return 4
    except (TranscribeError, TranslateError) as exc:
        _warn(str(exc))
        return 5
    except (ValueError, KeyError) as exc:
        _warn(str(exc))
        return 2
    except KeyboardInterrupt:
        _warn("interrupted")
        return 130
    except BrokenPipeError:  # pragma: no cover
        return 0
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
