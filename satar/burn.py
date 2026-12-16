"""Call ffmpeg with the right filter, so nobody has to learn ASS.

Two things go wrong with a hand-written ``-vf ass=...`` call: paths with a
colon or a comma break the filtergraph parser, and the subtitle file has to
match the frame size or the text lands in the wrong place. Both are handled
here.
"""

from __future__ import annotations

import contextlib
import json
import os
import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from typing import List, Optional, Sequence, Tuple

__all__ = ["FfmpegError", "ffmpeg_path", "probe_size", "escape_filter_path", "burn"]


class FfmpegError(RuntimeError):
    """ffmpeg or ffprobe is missing, or failed."""


def ffmpeg_path() -> str:
    exe = os.environ.get("SATAR_FFMPEG") or shutil.which("ffmpeg")
    if not exe:
        raise FfmpegError(
            "ffmpeg not found. Install it (apt install ffmpeg, brew install ffmpeg) "
            "or point SATAR_FFMPEG at the binary."
        )
    return exe


def _ffprobe_path() -> str:
    exe = os.environ.get("SATAR_FFPROBE") or shutil.which("ffprobe")
    if not exe:
        raise FfmpegError("ffprobe not found; it ships with ffmpeg")
    return exe


def probe_size(path: str) -> Tuple[int, int, float]:
    """Return ``(width, height, duration)`` for a video, rotation applied."""
    command = [
        _ffprobe_path(),
        "-v",
        "error",
        "-select_streams",
        "v:0",
        "-show_entries",
        "stream=width,height,duration:format=duration",
        "-of",
        "json",
        path,
    ]
    try:
        result = subprocess.run(command, capture_output=True, text=True, check=False)
    except OSError as exc:  # pragma: no cover
        raise FfmpegError(str(exc)) from exc
    if result.returncode != 0:
        raise FfmpegError("ffprobe could not read %s: %s" % (path, result.stderr.strip()))
    try:
        data = json.loads(result.stdout or "{}")
        stream = (data.get("streams") or [{}])[0]
        width = int(stream.get("width") or 0)
        height = int(stream.get("height") or 0)
        duration = float(
            stream.get("duration") or data.get("format", {}).get("duration") or 0
        )
    except (ValueError, TypeError, KeyError) as exc:
        raise FfmpegError("could not parse ffprobe output for %s: %s" % (path, exc)) from exc
    if width <= 0 or height <= 0:
        raise FfmpegError("no video stream found in %s" % path)
    return width, height, duration


def escape_filter_path(path: str) -> str:
    """Escape a path for use inside an ffmpeg filtergraph option."""
    escaped = path
    for char in ("\\", ":", "'", "[", "]", ",", ";"):
        escaped = escaped.replace(char, "\\" + char)
    return escaped


@dataclass
class BurnResult:
    output: str
    command: List[str]
    width: int
    height: int

    def describe(self) -> str:
        return "%s  %dx%d" % (self.output, self.width, self.height)


def _temporary_output(destination: str) -> str:
    """A scratch path beside ``destination`` that ffmpeg can still name.

    The suffix is kept so ffmpeg picks the same muxer it would have picked for
    the real name; the leading dot keeps it out of the way in a directory
    listing. Being in the same directory also keeps the final rename on one
    filesystem, so it is atomic.
    """
    directory = os.path.dirname(destination) or "."
    stem, extension = os.path.splitext(os.path.basename(destination))
    handle, path = tempfile.mkstemp(
        prefix="." + stem + ".", suffix=".part" + extension, dir=directory
    )
    os.close(handle)
    # mkstemp creates 0600. The file is about to be the user's video, so give
    # it the mode a plain open() would have given it.
    mask = os.umask(0)
    os.umask(mask)
    os.chmod(path, 0o666 & ~mask)
    return path


def burn(
    video: str,
    subtitles: str,
    output: str,
    *,
    crf: int = 20,
    codec: str = "libx264",
    preset: str = "medium",
    fonts_dir: Optional[str] = None,
    scale_to: Optional[Tuple[int, int]] = None,
    audio: str = "copy",
    dry_run: bool = False,
    extra_output_args: Sequence[str] = (),
) -> BurnResult:
    """Burn an ASS file into a video with ffmpeg.

    ffmpeg writes to a temporary file beside ``output`` and the file is
    renamed into place only when the encode succeeds, so an interrupted or
    failed burn leaves no half-written video where the finished one should be.
    0.1.6 wrote straight to ``output``: a SIGINT at 40% left a truncated file
    with the right name, which plays as far as it got and looks like a
    complete export that lost its tail.
    """
    if not os.path.exists(video):
        raise FfmpegError("no such video: %s" % video)
    if not os.path.exists(subtitles):
        raise FfmpegError("no such subtitle file: %s" % subtitles)

    width, height, _duration = probe_size(video)

    filters: List[str] = []
    if scale_to and (scale_to[0] != width or scale_to[1] != height):
        filters.append(
            "scale=%d:%d:force_original_aspect_ratio=decrease,pad=%d:%d:(ow-iw)/2:(oh-ih)/2"
            % (scale_to[0], scale_to[1], scale_to[0], scale_to[1])
        )

    # Run ffmpeg from the subtitle's directory and pass a bare filename when
    # that is possible: it sidesteps most filtergraph escaping entirely.
    subtitle_dir = os.path.dirname(os.path.abspath(subtitles)) or "."
    subtitle_name = os.path.basename(subtitles)
    ass_option = "ass=%s" % escape_filter_path(subtitle_name)
    if fonts_dir:
        ass_option += ":fontsdir=%s" % escape_filter_path(os.path.abspath(fonts_dir))
    filters.append(ass_option)

    command = [
        ffmpeg_path(),
        "-hide_banner",
        "-y",
        "-i",
        os.path.abspath(video),
        "-vf",
        ",".join(filters),
        "-c:v",
        codec,
        "-preset",
        preset,
        "-crf",
        str(crf),
        "-pix_fmt",
        "yuv420p",
    ]
    if audio == "copy":
        command.extend(["-c:a", "copy"])
    elif audio == "none":
        command.append("-an")
    command.extend(extra_output_args)
    destination = os.path.abspath(output)

    if dry_run:
        return BurnResult(
            output=output, command=command + [destination], width=width, height=height
        )

    directory = os.path.dirname(destination) or "."
    if not os.path.isdir(directory):
        raise FfmpegError("no such directory: %s" % directory)

    temporary = _temporary_output(destination)
    try:
        result = subprocess.run(
            command + [temporary],
            capture_output=True,
            text=True,
            cwd=subtitle_dir,
            check=False,
        )
        if result.returncode != 0:
            tail = "\n".join(result.stderr.strip().splitlines()[-12:])
            raise FfmpegError("ffmpeg failed:\n%s" % tail)
        os.replace(temporary, destination)
    except BaseException:
        # Covers a failed encode and a Ctrl-C alike: ffmpeg's half-written
        # file goes, and whatever was at the destination before stays there.
        with contextlib.suppress(OSError):
            os.unlink(temporary)
        raise
    return BurnResult(
        output=output, command=command + [destination], width=width, height=height
    )
