"""Measure how wide a line will actually be on screen, in any script.

Two backends:

``pil``
    Exact. Pillow with Raqm lays the text out with HarfBuzz, so joined Arabic
    letters, lam-alef ligatures, Devanagari conjuncts and bidi runs are
    measured as they are drawn. The font is sized with
    :attr:`sutur.fonts.Face.em_px` so the number matches what libass renders.

``estimate``
    A table of per-character widths in em units. No dependencies, roughly
    +/-15% on Arabic. Used only when Pillow or Raqm is missing.

Characters the chosen font has no glyph for are measured with the font
libass would substitute, at the size libass would use, and the line written
for ASS pins that run to the same em with ``\\fn`` and ``\\fs`` so the size
holds wherever it is drawn. Every caption also carries an explicit paragraph
direction: U+202B (right-to-left embedding) for a caption that reads right to
left and U+202A (left-to-right embedding) for one that reads left to right,
closed with U+202C (pop directional formatting). Without them libass decides
the direction of each line from its first characters, so an Arabic caption
that opens with a number is laid out left to right and reads backwards, and a
Latin caption whose second line opens with Arabic flips under it.

2.0.0 sets the direction of the *caption*, not of the line: a wrapped Arabic
caption whose last line is a Latin name is still an Arabic caption, and every
line of it reads right to left. See :meth:`Measurer.ass_text`.
"""

from __future__ import annotations

import os
import unicodedata
from typing import Dict, List, Optional, Sequence, Tuple, Union

from .fonts import Face, FontError, load_default_face, load_face
from .scripts import caption_script, script_name

__all__ = [
    "Measurer",
    "MeasurerChooser",
    "RLE",
    "LRE",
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
#: Left-to-right embedding, the other half of the same pair.
LRE = "\u202a"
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

#: Invisible controls that take no room on the line. The embeddings and
#: overrides belong here: they are written into the ASS text field to set a
#: direction, and a width table that charged them half an em would make a
#: measured line wider than the line it measures.
_ZERO_WIDTH_CONTROLS = frozenset(
    "\u200b\u200c\u200d\u200e\u200f\u061c\u202a\u202b\u202c\u202d\u202e"
    "\u2066\u2067\u2068\u2069\ufeff"
)


def estimate_em(char: str) -> float:
    """Rough advance width of one character, in em units."""
    if char in _ZERO_WIDTH_CONTROLS:
        return 0.0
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
        style_face: Optional[Face] = None,
    ) -> None:
        self.face = face
        self.em_px = float(em_px)
        self.bold = bold
        self.fallback_matched = fallback_matched
        #: The face the ASS *style* names. When a caption is set in another
        #: face, :meth:`ass_text` names that face on the event itself, so one
        #: subtitle file can hold captions in several scripts.
        self.style_face = style_face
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

    def ass_text(self, text: str, direction: Optional[str] = None) -> str:
        """Turn one caption line into the ASS text field.

        Three things go in, and all three are needed to get a line that reads
        in the right order at one size:

        - **The paragraph direction.** ``direction`` is the direction of the
          caption this line belongs to - ``"rtl"`` or ``"ltr"`` - and every
          line of a caption carries the same one, because a caption reads one
          way however it was wrapped. ``"rtl"`` writes U+202B ... U+202C and
          ``"ltr"`` writes U+202A ... U+202C, both zero width. Without them
          libass picks each line's direction from that line's first
          characters: an Arabic caption that opens with a number reads
          backwards, and a Latin caption whose last line opens with Arabic
          flips under it. Measured on ffmpeg 8.1.3 against the same text
          wrapped by hand, in ``tests/test_render.py``.

          ``direction=None`` keeps 0.1.x's per-line rule for callers that
          format a single line with no caption around it: a line carrying
          right-to-left text is set right to left, and a line with none is
          left alone.
        - **The face, when it is not the style's.** A caption in another
          script is drawn by the face chosen for that script, named on the
          event with ``\\fn`` and sized with ``\\fs`` so it comes out at the
          same em as every other caption in the file.
        - **The size of a substituted run.** A character the caption font
          cannot draw is drawn by another face, and libass sizes that face by
          its own ascender-descender box, so the glyph lands at a size nothing
          here controls - a percent sign at twice the caption size. ``\\fn``
          and ``\\fs`` on the run pin it to the em the line was measured at.

        Escaping is applied too, for the two characters ASS treats as markup.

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
        lead = self._face_override()
        if direction is None:
            if not has_rtl(text):
                return lead + body
            direction = "rtl"
        if direction not in ("rtl", "ltr"):
            raise ValueError("direction must be 'rtl', 'ltr' or None")
        return lead + (RLE if direction == "rtl" else LRE) + body + PDF

    def _face_override(self) -> str:
        """``\\fn``/``\\fs`` for this face when the style names another one."""
        if self.style_face is None:
            return ""
        if os.path.realpath(self.style_face.path) == os.path.realpath(self.face.path):
            return ""
        size = self.ass_font_size
        if family_resolves_to(self.face, self.bold):
            return "{\\fn%s\\fs%.1f}" % (_ass_family(self.face.family), size)
        return "{\\fs%.1f}" % size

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


# --------------------------------------------------------------------------
# one measurer per caption
# --------------------------------------------------------------------------


class MeasurerChooser:
    """A measurer for each caption, chosen from that caption's own script.

    0.1.x chose one face for the whole file by scoring every character in it,
    which is the right question for a file in one language and the wrong one
    for a file in four: the Hebrew cue, the Devanagari cue and the Arabic cue
    cannot all be set in the same face, and the file-wide score would pick the
    face that misses least and draw the rest as boxes.

    2.0.0 asks per caption. The face comes from the caption's script, through
    the same tiers :func:`sutur.fonts.load_default_face` uses, and every
    measurer it hands out is built at the same ``em_px`` so the sizes match
    across scripts - which is the point of the library.

    ``family`` and ``font_file`` pin one face for every caption, as ``--font``
    and ``--font-file`` always did. That face still has to be able to set the
    caption's script: a caption in a face that cannot draw it is drawn by
    libass in a font nobody chose, at a size sutur cannot measure, so it stops
    with :class:`sutur.fonts.FontError` instead.
    """

    def __init__(
        self,
        em_px: float = 62,
        bold: bool = True,
        backend: str = "auto",
        family: Optional[str] = None,
        font_file: Optional[str] = None,
        fallback_matched: bool = False,
        fallback: Optional[Union[Face, Sequence[Face]]] = None,
    ) -> None:
        self.em_px = float(em_px)
        self.bold = bold
        self.backend = backend
        self.fallback_matched = fallback_matched
        if fallback is None:
            self._fallback = None
        elif isinstance(fallback, Face):
            self._fallback = [fallback]
        else:
            self._fallback = list(fallback)
        #: The face pinned by ``--font`` or ``--font-file``, if any.
        self.fixed_face: Optional[Face] = None
        if font_file:
            self.fixed_face = load_face(font_file, bold=bold)
        elif family:
            self.fixed_face = load_face(family, bold=bold)
        #: The face the ASS style names. Set by :meth:`set_document_face`.
        self.style_face: Optional[Face] = None
        self._measurers: Dict[str, Measurer] = {}

    # -- choosing -----------------------------------------------------------

    def face_for(self, text: str) -> Face:
        """The face to set ``text`` in."""
        script = caption_script(text)
        face = self.fixed_face
        if face is None:
            face = load_default_face(bold=self.bold, text=text)
        if not face.covers(script):
            raise FontError(
                "%s has no %s glyphs, so every caption would be drawn with a "
                "substituted font. Pick one with: sutur fonts"
                % (face.family, script_name(script))
            )
        if script == "other":
            missing = face.missing(text)
            if missing:
                raise FontError(
                    "no font on this machine can set this text: %s is written "
                    "in a script sutur does not know, and %s has no glyph for "
                    "%s. Pass --font-file with a font that can draw it"
                    % (
                        "the caption",
                        face.family,
                        " ".join(repr(char) for char in missing[:6]),
                    )
                )
        return face

    def measurer_for(self, text: str) -> Measurer:
        """A measurer for ``text``, cached per face."""
        return self.measurer_for_face(self.face_for(text))

    def measurer_for_face(self, face: Face) -> Measurer:
        """A measurer for one face at this chooser's em size, cached."""
        measurer = self._measurers.get(face.path)
        if measurer is None:
            measurer = Measurer(
                face,
                self.em_px,
                fallback=self._fallback,
                backend=self.backend,
                bold=self.bold,
                fallback_matched=self.fallback_matched,
                style_face=self.style_face,
            )
            self._measurers[face.path] = measurer
        else:
            measurer.style_face = self.style_face
        return measurer

    def dominant_face(self, texts: Sequence[str]) -> Face:
        """The face most of these captions are set in.

        The ASS style has to name one face; the others are named on the events
        that need them. The one most captions use is the least work for libass
        and the one a reader sees first. Ties go to the caption that comes
        first, so the file's own order decides.
        """
        counts: Dict[str, int] = {}
        order: List[str] = []
        faces: Dict[str, Face] = {}
        for text in texts:
            face = self.face_for(text)
            if face.path not in faces:
                faces[face.path] = face
                order.append(face.path)
            counts[face.path] = counts.get(face.path, 0) + 1
        if not order:
            return load_default_face(bold=self.bold, text="")
        return faces[max(order, key=lambda path: (counts[path], -order.index(path)))]

    def set_document_face(self, face: Face) -> None:
        """Name ``face`` in the style, so other faces are named on their events."""
        self.style_face = face
        for measurer in self._measurers.values():
            measurer.style_face = face

    def measurers(self) -> List[Measurer]:
        """Every measurer handed out so far, for reporting."""
        return list(self._measurers.values())
