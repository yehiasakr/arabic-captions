"""Command line: satar break | build | burn | presets | fonts."""

from __future__ import annotations

import argparse
import json
import os
import sys
import unicodedata
from typing import Optional, Sequence, Tuple

from . import __version__
from .ass import ALIGN, AssDocument, Style, ass_time, colour
from .breaks import has_rtl, is_rtl, wrap_report
from .burn import FfmpegError, burn as burn_video, probe_size
from .fonts import DEFAULT_FAMILIES, FontError, list_arabic_fonts, load_face, load_default_face
from .presets import PRESETS, get_preset, preset_for_size
from .subtitles import build_events, parse_subtitles, text_to_cues
from .widths import Measurer, have_exact_backend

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
        help="font family installed on this machine (default: the best Arabic "
        "font here that can draw the whole line)",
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
        default="raw",
        help="when the font lacks a glyph (Latin, %%): leave its size to libass "
        "(raw, default) or pin it with inline overrides (match). Pinning makes "
        "the size exact, and on some libass builds it lays the line out "
        "backwards, so it is opt-in "
        "(match). Overrides make widths exact but some libass builds reorder "
        "the line around them",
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
        prog="satar",
        description="Arabic captions that fit: measured line breaks, ASS subtitles, "
        "and a one-command burn through ffmpeg.",
    )
    parser.add_argument("--version", action="version", version="satar %s" % __version__)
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
    builder.add_argument("--title", default="satar captions", help="ASS title")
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

    sub.add_parser("presets", help="list the frame presets")
    fonts = sub.add_parser("fonts", help="list Arabic fonts installed here")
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


def _measurer(args: argparse.Namespace, preset, text: str = "") -> Measurer:
    bold = not args.no_bold
    if args.font_file:
        face = load_face(args.font_file, bold=bold)
    elif args.font is None:
        # nothing was asked for: take the best Arabic font this machine has,
        # preferring one that can draw every character of this text
        face = load_default_face(bold=bold, text=text)
    else:
        face = load_face(args.font, bold=bold)
    if not face.covers_arabic:
        # libass would substitute another font for every Arabic letter and
        # draw it at a size we cannot predict, so stop here instead.
        raise FontError(
            "%s has no Arabic glyphs, so every caption would be drawn with a "
            "substituted font. Pick one with: satar fonts" % face.family
        )
    return Measurer(
        face,
        preset.em_px,
        backend=args.backend,
        bold=not args.no_bold,
        fallback_matched=getattr(args, "fallback_size", "raw") == "match",
    )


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


def _style(args: argparse.Namespace, preset, measurer: Measurer, text: str = "") -> Style:
    alignment = ALIGN[_resolve_alignment(args.align, text)]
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
    sys.stderr.write("satar: %s\n" % message)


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


def _report_font(measurer: Measurer, units) -> list:
    """Say which captions will be drawn in a borrowed glyph, cue by cue.

    A caption font with no Latin (Noto Sans Arabic is the usual one) makes
    libass borrow a glyph from another face and size that face by its own
    metrics, so the run comes out at a different size from the rest of the
    line. The warning used to be one line for the whole file, which cannot say
    which caption it lands on; on a 320-cue file it named no cue at all. Each
    cue now gets its own line, and the same list goes into ``--json``.
    """
    if measurer.backend != "pil":
        _warn(
            "measuring with estimated widths (Pillow with Raqm not available); "
            "line breaks may be up to ~15% off"
        )
    borrowed = []
    for label, text, meta in units:
        # Letters, digits and anything outside ASCII are worth a warning: a
        # borrowed Latin word, or an emoji, is a different size and a different
        # shape. A borrowed ASCII comma or percent sign is neither, and warning
        # about one on every cue would train people to ignore the warning.
        substituted = [
            ch
            for ch in measurer.face.missing(text)
            if unicodedata.category(ch)[0] in ("L", "N") or not ch.isascii()
        ]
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
    if len(borrowed) > _MAX_CUE_WARNINGS:
        _warn(
            "%d more cue(s) borrow glyphs; the first %d are listed above"
            % (len(borrowed) - _MAX_CUE_WARNINGS, _MAX_CUE_WARNINGS)
        )
    if borrowed:
        _warn(
            "%s has no glyph for those characters, so they are drawn from "
            "another face at a size satar does not control: %d of %d cue(s) "
            "carry at least one. A face that covers both scripts avoids it; "
            "--font takes a family name, or run: satar fonts"
            % (measurer.face.family, len(borrowed), len(units))
        )
    return borrowed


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
    measurer = _measurer(args, preset, content)
    suffix = os.path.splitext(args.input)[1].lower()

    if suffix in (".ass", ".ssa"):
        _warn("%s is already an ASS file; burn it with: satar burn VIDEO --ass %s" % (args.input, args.input))
        return 2
    if suffix in (".srt", ".vtt"):
        cues = parse_subtitles(content)
    else:
        if not args.duration:
            _warn("plain text needs --duration SECONDS to place the captions")
            return 2
        cues = text_to_cues(
            content,
            args.duration,
            measurer,
            preset.max_text_width,
            max_lines=preset.max_lines,
        )
    if not cues:
        _warn("no cues found in %s" % args.input)
        return 2

    borrowed = _report_font(measurer, _cue_units(cues))
    events = build_events(cues, measurer, preset.max_text_width, preset.max_lines)

    document = AssDocument(
        width=preset.width,
        height=preset.height,
        style=_style(args, preset, measurer, content),
        title=args.title,
        generator="satar %s" % __version__,
    )
    for start, end, lines in events:
        document.add_lines(start, end, lines, formatter=measurer.ass_text)
    document.write(args.output)

    if args.json:
        print(
            json.dumps(
                {
                    "output": args.output,
                    "cues": len(events),
                    "preset": preset.name,
                    "frame": [preset.width, preset.height],
                    "font": measurer.face.family,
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
                measurer.face.family,
                preset.em_px,
            )
        )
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
    measurer = _measurer(args, preset, source_text)
    borrowed = []

    if args.ass:
        ass_path = args.ass
        if not os.path.exists(ass_path):
            _warn("no such file: %s" % ass_path)
            return 2
        events = None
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
                measurer,
                preset.max_text_width,
                max_lines=preset.max_lines,
            )
        else:
            cues = parse_subtitles(content)
        if not cues:
            _warn("no captions found in %s" % source)
            return 2
        borrowed = _report_font(measurer, _cue_units(cues))
        events = build_events(cues, measurer, preset.max_text_width, preset.max_lines)

        ass_path = args.ass_out or os.path.splitext(args.output)[0] + ".ass"
        document = AssDocument(
            width=preset.width,
            height=preset.height,
            style=_style(args, preset, measurer, content),
            title=os.path.basename(args.video),
            generator="satar %s" % __version__,
        )
        for start, end, lines in events:
            document.add_lines(start, end, lines, formatter=measurer.ass_text)
        document.write(ass_path)

    fonts_dir = os.path.dirname(os.path.abspath(measurer.face.path)) if args.font_file else None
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
