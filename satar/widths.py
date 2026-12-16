"""Measure how wide a line of Arabic will actually be on screen.

Two backends:

``pil``
    Exact. Pillow with Raqm lays the text out with HarfBuzz, so joined Arabic
    letters, lam-alef ligatures and bidi runs are measured as they are drawn.
    The font is sized with :attr:`satar.fonts.Face.em_px` so the number
    matches what libass renders.

``estimate``
    A table of per-character widths in em units. No dependencies, roughly
    +/-15% on Arabic. Used only when Pillow or Raqm is missing.

Characters the chosen font has no glyph for are measured with the font
libass would substitute, at the size libass would use, and the line written
for ASS pins that run to the same em with ``\\fn`` and ``\\fs`` so the size
holds wherever it is drawn. Every right-to-left line also carries U+202B and
U+202C, because libass otherwise decides the direction of a line from its
first characters and lays an Arabic caption that opens with a number out
left to right. See :meth:`Measurer.ass_text`.
"""

from __future__ import annotations

import os
import unicodedata
from typing import Dict, List, Optional, Sequence, Tuple, Union

from .fonts import Face, FontError, load_face

__all__ = [
    "Measurer",
    "RLE",
    "PDF",
    "estimate_width",
    "estimate_em",
    "have_exact_backend",
]

#: Right-to-left embedding and pop directional formatting. libass reads the
#: paragraph direction from the alignment and gets a line that starts with a
#: digit or a Latin word wrong; these two characters fix the direction at the
#: source. Zero width, so they change no measurement.
RLE = "\u202b"
PDF = "\u202c"

try:  # pragma: no cover - exercised by whichever branch the machine takes
    from PIL import ImageFont, features as _pil_features

    _HAVE_PIL = True
    _HAVE_RAQM = bool(_pil_features.check("raqm"))
except Exception:  # pragma: no cover
    ImageFont = None  # type: ignore[assignment]
    _HAVE_PIL = False
    _HAVE_RAQM = False

#: Families tried, in order, for characters the caption font cannot draw.
FALLBACK_FAMILIES = (
    "Noto Sans",
    "DejaVu Sans",
    "Liberation Sans",
    "Arial",
    "Helvetica",
    "Noto Naskh Arabic",
)

_FALLBACK_CHAIN: Dict[bool, List[Face]] = {}


def have_exact_backend() -> bool:
    """True when Pillow with Raqm is available, so widths can be exact."""
    return _HAVE_PIL and _HAVE_RAQM


def fallback_chain(bold: bool = True) -> List[Face]:
    """Fonts to try, in order, for glyphs the caption font does not have.

    A chain rather than one font: a Latin face covers `%` and `BNP`, an
    Arabic face covers a caption font that turns out not to have Arabic at
    all. Each character is measured with the first face in the chain that
    actually has it, which is also how libass picks.
    """
    if bold in _FALLBACK_CHAIN:
        return _FALLBACK_CHAIN[bold]
    chain: List[Face] = []
    for family in FALLBACK_FAMILIES:
        try:
            face = load_face(family, bold=bold)
        except FontError:
            continue
        if face.codepoints:
            chain.append(face)
    _FALLBACK_CHAIN[bold] = chain
    return chain


def default_fallback_face(bold: bool = True) -> Optional[Face]:
    """The first font of the fallback chain."""
    chain = fallback_chain(bold)
    return chain[0] if chain else None


# --------------------------------------------------------------------------
# the estimate backend
# --------------------------------------------------------------------------

# Widths in em units. Arabic letters vary a lot (alef is narrow, sad is wide);
# these are per-letter-class averages for a typical naskh or sans Arabic face.
_ARABIC_NARROW = set("اأإآلأ")
_ARABIC_MEDIUM = set("رزودذةؤء")
_ARABIC_WIDE = set("سشصضقفطظمهك")
_LATIN_NARROW = set("iljtfrI.,:;!|'")
_LATIN_WIDE = set("mwMW@%&")

_DIACRITICS = set(
    "\u0610\u0611\u0612\u0613\u0614\u0615\u061a\u064b\u064c\u064d\u064e\u064f"
    "\u0650\u0651\u0652\u0653\u0654\u0655\u0656\u0657\u0658\u0659\u065a\u065b"
    "\u065c\u065d\u065e\u065f\u0670\u06d6\u06d7\u06d8\u06d9\u06da\u06db\u06dc"
    "\u06df\u06e0\u06e1\u06e2\u06e3\u06e4\u06e7\u06e8\u06ea\u06eb\u06ec\u06ed"
    "\u200c\u200d\u200e\u200f\u061c"
)


def estimate_em(char: str) -> float:
    """Rough advance width of one character, in em units."""
    if char in _DIACRITICS:
        return 0.0
    if char == " ":
        return 0.26
    if char == "\u00a0":
        return 0.26
    if char == "\u0640":  # tatweel
        return 0.55
    if char in _ARABIC_NARROW:
        return 0.31
    if char in _ARABIC_MEDIUM:
        return 0.42
    if char in _ARABIC_WIDE:
        return 0.54
    if "\u0600" <= char <= "\u06ff" or "\u0750" <= char <= "\u077f":
        return 0.47  # Arabic letter not in the tables above
    if "\u0660" <= char <= "\u0669" or "\u06f0" <= char <= "\u06f9":
        return 0.50  # Arabic-Indic digits
    if char.isdigit():
        return 0.55
    if char in _LATIN_NARROW:
        return 0.28
    if char in _LATIN_WIDE:
        return 0.80
    if char.isascii() and char.isalpha():
        return 0.58 if char.isupper() else 0.50
    if char in "،؛؟":
        return 0.32
    if char in "«»\"'”’":
        return 0.35
    if char in "—…":
        return 1.00
    if char in "–":
        return 0.50
    if char in "،,.;:!?-()[]{}":
        return 0.30
    if unicodedata.combining(char):
        return 0.0
    if unicodedata.east_asian_width(char) in ("W", "F"):
        return 1.0
    return 0.50


def estimate_width(text: str, em_px: float) -> float:
    """Estimated width of ``text`` in pixels for a given em size."""
    return sum(estimate_em(ch) for ch in text) * em_px


def _ass_family(family: str) -> str:
    """A family name safe to put inside an ASS override block."""
    return family.replace("{", "").replace("}", "").replace("\\", "").strip()


_RESOLVES: Dict[Tuple[str, str, bool], bool] = {}


def family_resolves_to(face: Face, bold: bool = True) -> bool:
    """True when fontconfig maps this family name back to this font file.

    ``\\fn`` is only worth emitting if the name leads libass to the file the
    width was measured from. A family that fontconfig resolves elsewhere (or
    not at all) is left to libass rather than named.
    """
    key = (face.path, face.family, bold)
    if key in _RESOLVES:
        return _RESOLVES[key]
    from .fonts import resolve_font

    try:
        path = resolve_font(face.family, bold=bold)
    except FontError:
        _RESOLVES[key] = False
        return False
    ok = os.path.realpath(path) == os.path.realpath(face.path)
    _RESOLVES[key] = ok
    return ok


# --------------------------------------------------------------------------
# the measurer
# --------------------------------------------------------------------------


class Measurer:
    """Turns strings into pixel widths for one font at one size.

    ``em_px`` is the size the text is *drawn* at: the height of the font's em
    square in pixels. The ASS ``Fontsize`` that produces it is
    :attr:`ass_font_size`, which differs per font because libass scales each
    face by its own ascender-to-descender box.
    """

    def __init__(
        self,
        face: Face,
        em_px: float = 62,
        fallback: Optional[Union[Face, Sequence[Face]]] = None,
        backend: str = "auto",
        bold: bool = True,
        fallback_matched: bool = False,
    ) -> None:
        self.face = face
        self.em_px = float(em_px)
        self.bold = bold
        self.fallback_matched = fallback_matched
        if fallback is None:
            self._fallback: Optional[List[Face]] = None
        elif isinstance(fallback, Face):
            self._fallback = [fallback]
        else:
            self._fallback = list(fallback)
        if backend == "auto":
            backend = "pil" if have_exact_backend() else "estimate"
        if backend not in ("pil", "estimate"):
            raise ValueError("backend must be 'auto', 'pil' or 'estimate'")
        if backend == "pil" and not have_exact_backend():
            raise ValueError(
                "the exact backend needs Pillow built with Raqm; "
                "use backend='estimate' or install a Pillow wheel"
            )
        self.backend = backend
        self._fonts: Dict[Tuple[str, float], object] = {}

    # -- construction helpers -------------------------------------------------

    @classmethod
    def from_family(
        cls,
        family: str = "Noto Sans Arabic",
        em_px: float = 62,
        bold: bool = True,
        font_file: Optional[str] = None,
        fallback: Optional[Union[Face, Sequence[Face]]] = None,
        backend: str = "auto",
    ) -> "Measurer":
        face = load_face(font_file or family, bold=bold)
        return cls(face, em_px, fallback=fallback, backend=backend, bold=bold)

    # -- measuring ------------------------------------------------------------

    @property
    def fallback(self) -> Optional[Face]:
        """The first face used for characters the caption font lacks."""
        return self.fallbacks[0] if self.fallbacks else None

    @property
    def fallbacks(self) -> List[Face]:
        if self._fallback is None:
            self._fallback = fallback_chain(self.bold)
        return self._fallback

    @property
    def ass_font_size(self) -> float:
        """The ``Fontsize`` to write into the ASS style for this em size."""
        scale = self.face.scale
        if scale <= 0:  # pragma: no cover - defensive
            return self.em_px
        return self.em_px / scale

    def width(self, text: str) -> float:
        """Width in pixels of ``text`` as libass will draw it."""
        if not text:
            return 0.0
        total = 0.0
        for run, face in self._runs(text):
            if face is self.face:
                px = self.em_px
            else:
                px = self.em_px if self.fallback_matched else self.ass_font_size
            if self.backend == "pil":
                total += self._pil_font(face, px).getlength(run)
            else:
                total += estimate_width(run, px)
        return total

    def ass_text(self, text: str) -> str:
        """Turn one caption line into the ASS text field.

        Three things go in, and all three are needed to get a line that reads
        in the right order at one size:

        - **The paragraph direction.** A line that starts with a digit or a
          Latin word is laid out left to right by libass, so an Arabic caption
          reads backwards: "12.5% من عائدات" comes out with the number at the
          wrong end. U+202B (right-to-left embedding) at the start of the line
          and U+202C (pop directional formatting) at the end fix the direction
          at the source. Measured on ffmpeg 8.1.3, and on the five shapes in
          ``tests/test_render.py``: digits first, a Latin name in the middle,
          digits only, pure Arabic, and all of them mixed. A line with no
          right-to-left text is left alone.
        - **The size of a substituted run.** A character the caption font
          cannot draw is drawn by another face, and libass sizes that face by
          its own ascender-descender box, so the glyph lands at a size nothing
          here controls - a percent sign at twice the caption size. ``\\fn``
          and ``\\fs`` on the run pin it to the em the line was measured at.
        - **Escaping**, for the two characters ASS treats as markup.

        0.1.3 removed the run splitting because a split line was coming out
        mirrored, and blamed the split. The split was not the cause: the
        paragraph direction was missing, and with the embedding in place the
        order survives the split. Both are on at once now.

        ``fallback_matched=False`` (``--fallback-size raw``) turns off the
        size pinning only. The direction is not optional.
        """
        from .ass import escape_text
        from .breaks import has_rtl

        if not self.fallback_matched:
            body = escape_text(text)
        else:
            body = self._pinned_text(text)
        if not has_rtl(text):
            return body
        return RLE + body + PDF

    def _pinned_text(self, text: str) -> str:
        """``text`` with every substituted run named and sized."""
        from .ass import escape_text

        nameable = family_resolves_to(self.face, self.bold)
        restore = (
            "{\\fn%s\\fs%.1f}" % (_ass_family(self.face.family), self.ass_font_size)
            if nameable
            else "{\\fs%.1f}" % self.ass_font_size
        )
        parts: List[str] = []
        for run, face in self._runs(text):
            escaped = escape_text(run)
            if face is self.face:
                parts.append(escaped)
                continue
            size = self.em_px / face.scale if face.scale else self.em_px
            if family_resolves_to(face, self.bold):
                parts.append(
                    "{\\fn%s\\fs%.1f}%s%s"
                    % (_ass_family(face.family), size, escaped, restore)
                )
            else:
                parts.append("{\\fs%.1f}%s%s" % (size, escaped, restore))
        return "".join(parts)

    def missing_glyphs(self, text: str) -> List[str]:
        """Characters in ``text`` that no font on this machine can draw."""
        missing: List[str] = []
        for char in text:
            if char.isspace() or char in missing:
                continue
            if not self.face.has(char) and not any(
                face.has(char) for face in self.fallbacks
            ):
                missing.append(char)
        return missing

    # -- internals ------------------------------------------------------------

    def _pil_font(self, face: Face, px: float):
        px = max(px, 1.0)
        key = (face.path, round(px, 3))
        font = self._fonts.get(key)
        if font is None:
            font = ImageFont.truetype(face.path, px, layout_engine=ImageFont.Layout.RAQM)
            self._fonts[key] = font
        return font

    def face_for(self, char: str) -> Face:
        """The face libass will use for one character, as far as we can tell."""
        if char.isspace() or self.face.has(char):
            return self.face
        for candidate in self.fallbacks:
            if candidate.has(char):
                return candidate
        return self.face

    def _runs(self, text: str) -> List[Tuple[str, Face]]:
        runs: List[Tuple[str, Face]] = []
        current = ""
        current_face = self.face
        for char in text:
            face = current_face
            if not char.isspace():
                face = self.face_for(char)
            if face is not current_face and current:
                runs.append((current, current_face))
                current = ""
            current_face = face
            current += char
        if current:
            runs.append((current, current_face))
        return runs

    # -- reporting ------------------------------------------------------------

    def describe(self) -> Dict[str, object]:
        fallback = self.fallback
        return {
            "font": self.face.family,
            "font_file": self.face.path,
            "em_px": round(self.em_px, 2),
            "ass_font_size": round(self.ass_font_size, 2),
            "libass_scale": round(self.face.scale, 4),
            "backend": self.backend,
            "fallback": fallback.family if fallback else None,
            "fallback_size": "matched" if self.fallback_matched else "raw",
        }
