"""Shared test helpers: a measurer that works with or without installed fonts."""

from __future__ import annotations

import shutil
import subprocess
import unittest

from satar.fonts import Face, FontError, load_face
from satar.widths import Measurer, have_exact_backend

CANDIDATES = (
    "Noto Sans Arabic",
    "Noto Naskh Arabic",
    "Noto Kufi Arabic",
    "DejaVu Sans",
    "Liberation Sans",
    "Noto Sans",
)


def system_face():
    """A real font that can set Arabic, or None when this machine has none.

    Coverage is checked, not assumed. A machine whose only candidate is a
    Latin font would otherwise run the calibration tests against .notdef
    boxes and produce a number that means nothing.
    """
    for family in CANDIDATES:
        try:
            face = load_face(family, bold=True)
        except FontError:
            continue
        if face.covers_arabic:
            return face
    return None


def synthetic_face() -> Face:
    """A face that needs no file, for tests of the estimate backend."""
    return Face(
        path="<none>",
        family="Test Face",
        units_per_em=1000,
        ascender=800,
        descender=-200,
        codepoints=set(),
    )


def estimate_measurer(em_px: float = 64) -> Measurer:
    """No font file needed: the estimate backend on a synthetic face."""
    return Measurer(synthetic_face(), em_px, backend="estimate")


def estimate_measurer_for(face, em_px: float = 64) -> Measurer:
    """The estimate backend on a real face, for comparing with exact widths."""
    return Measurer(face, em_px, backend="estimate")


def covering_face(text: str = ""):
    """The first installed face that can draw every character of ``text``.

    Widths are only guaranteed for a font that needs no substitution, so the
    calibration tests ask for one instead of taking whichever resolves first.
    """
    for family in CANDIDATES:
        try:
            face = load_face(family, bold=True)
        except FontError:
            continue
        if face.covers_arabic and (not text or not face.missing(text)):
            return face
    return None


def exact_measurer(em_px: float = 64, family=None, text: str = ""):
    if family is None:
        face = covering_face(text) or system_face()
    else:
        try:
            face = load_face(family, bold=True)
        except FontError:
            face = None
    if face is None or not have_exact_backend():
        raise unittest.SkipTest("no font file or no Pillow/Raqm on this machine")
    return Measurer(face, em_px, backend="pil")


def have_ffmpeg() -> bool:
    return bool(shutil.which("ffmpeg") and shutil.which("ffprobe"))


def have_arabic_font() -> bool:
    return system_face() is not None


def make_video(path: str, seconds: float = 1.0, size: str = "320x240") -> str:
    """A tiny silent test clip."""
    subprocess.run(
        [
            shutil.which("ffmpeg") or "ffmpeg",
            "-hide_banner",
            "-y",
            "-f",
            "lavfi",
            "-i",
            "color=c=0x203040:s=%s:d=%s" % (size, seconds),
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            path,
        ],
        check=True,
        capture_output=True,
    )
    return path
