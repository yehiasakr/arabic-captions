"""Find a font file and read the metrics libass will actually use.

Two jobs:

1. Turn a family name (``Noto Sans Arabic``) into a file path, using
   fontconfig when it is installed and a directory scan when it is not.
2. Read the numbers out of the font file that decide how big a glyph is
   drawn at a given ASS ``Fontsize``.

That second job matters more than it looks. libass does not treat
``Fontsize`` as the em size. It scales each face so that the font's own
ascender-to-descender box equals ``Fontsize``. For Noto Sans Arabic the box
is 2112 units against a 1000-unit em, so glyphs come out at 0.47 of the
size a naive measurement predicts - a line that measures 900px in a naive
model renders about 425px wide. Any line breaking built on the naive number
produces captions half as long as intended.
"""

from __future__ import annotations

import os
import shutil
import struct
import subprocess
from dataclasses import dataclass, field
from typing import Dict, Iterable, List, Optional, Sequence, Set

from .scripts import SAMPLE, caption_script, language_of, script_name

__all__ = [
    "FontError",
    "Face",
    "load_face",
    "load_default_face",
    "resolve_font",
    "list_arabic_fonts",
    "list_script_fonts",
    "font_search_dirs",
    "candidate_faces",
    "families_for_script",
    "DEFAULT_FAMILIES",
    "EXPECTED_FAMILY",
    "COVERING_FAMILIES",
    "SCRIPT_FAMILIES",
    "ARABIC_SAMPLE",
]

#: Where to look for fonts when fontconfig is unavailable.
FONT_DIRS = (
    "/usr/share/fonts",
    "/usr/local/share/fonts",
    os.path.expanduser("~/.fonts"),
    os.path.expanduser("~/.local/share/fonts"),
    "/Library/Fonts",
    "/System/Library/Fonts",
    os.path.expanduser("~/Library/Fonts"),
    "C:\\Windows\\Fonts",
)

_EXTENSIONS = (".ttf", ".otf", ".ttc", ".otc")

#: Letters every Arabic font has. Used to tell a font that can set Arabic
#: from one that only claims to.
ARABIC_SAMPLE = SAMPLE["arabic"]

#: Tried in order when the user does not name a font.
#: Fonts drawn for Arabic first, and the ones people expect to see. A face
#: designed for the script beats a general one that happens to carry its
#: letters, so these come before anything else when they can draw the line.
DEFAULT_FAMILIES = (
    "Cairo",
    "Almarai",
    "IBM Plex Sans Arabic",
    "Tajawal",
    "Noto Sans Arabic",
    "Noto Naskh Arabic",
    "Noto Kufi Arabic",
    "Geeza Pro",
    "Segoe UI",
)

#: The face people expect for Arabic captions when nothing drawn for the
#: script can cover the whole line. It gets used anyway, with a borrowed glyph
#: and a warning, because it is the right typeface for the job.
EXPECTED_FAMILY = "Noto Sans Arabic"

#: General fonts that carry Arabic letters as well as Latin. Last resort: one
#: of these draws the whole line at one size, at the cost of Arabic that looks
#: like an afterthought.
COVERING_FAMILIES = (
    "Noto Sans Arabic UI",
    "Noto Sans",
    "Liberation Sans",
    "DejaVu Sans",
    "DejaVu Sans Mono",
)

#: Faces drawn for one script, in the order people expect them. Tier one of the
#: font choice: a face drawn for the script beats a general face that happens
#: to carry its letters, because a caption in a borrowed face is a caption in
#: the wrong typeface. 0.1.5 settled that for Arabic; 2.0.0 asks the same
#: question of every other script.
SCRIPT_FAMILIES: Dict[str, tuple] = {
    "arabic": DEFAULT_FAMILIES,
    "hebrew": (
        "Noto Sans Hebrew",
        "Noto Serif Hebrew",
        "David CLM",
        "Frank Ruehl CLM",
        "Narkisim",
        "Arial Hebrew",
        "Segoe UI",
        "Tahoma",
    ),
    "devanagari": (
        "Noto Sans Devanagari",
        "Noto Serif Devanagari",
        "Mukta",
        "Lohit Devanagari",
        "Sahadeva",
        "Mangal",
        "Nirmala UI",
    ),
    "cyrillic": (
        "Noto Sans",
        "Noto Serif",
        "PT Sans",
        "Roboto",
        "DejaVu Sans",
        "Liberation Sans",
        "Arial",
    ),
    "greek": (
        "Noto Sans",
        "Noto Serif",
        "DejaVu Sans",
        "Liberation Sans",
        "Roboto",
        "Arial",
    ),
    "latin": (
        "Noto Sans",
        "Noto Serif",
        "DejaVu Sans",
        "Liberation Sans",
        "Roboto",
        "Arial",
        "Helvetica",
    ),
    "thai": (
        "Noto Sans Thai",
        "Noto Looped Thai",
        "Noto Serif Thai",
        "Sarabun",
        "Tahoma",
    ),
}

#: Han, kana and hangul share their faces: one CJK face draws all three, and a
#: Japanese caption carries both kana and Han characters, so splitting them
#: would send one caption to a face that cannot draw half of it.
SCRIPT_FAMILIES["han"] = SCRIPT_FAMILIES["kana"] = SCRIPT_FAMILIES["hangul"] = (
    "Noto Sans CJK SC",
    "Noto Sans CJK JP",
    "Noto Sans SC",
    "Noto Sans JP",
    "Noto Sans KR",
    "Source Han Sans SC",
    "Source Han Sans JP",
    "Droid Sans Fallback",
    "WenQuanYi Zen Hei",
    "Microsoft YaHei",
    "Malgun Gothic",
)

#: A script with no entry above is set in a general face that covers it.
_DEFAULT_SCRIPT = "arabic"


class FontError(RuntimeError):
    """No usable font file could be found."""


def font_search_dirs() -> List[str]:
    """Directories scanned when fontconfig is not available."""
    dirs: List[str] = []
    env = os.environ.get("SUTUR_FONT_DIRS", "")
    if env:
        dirs.extend(p for p in env.split(os.pathsep) if p)
    for d in FONT_DIRS:
        if os.path.isdir(d):
            dirs.append(d)
    return dirs


def _iter_font_files(dirs: Iterable[str]) -> Iterable[str]:
    for root in dirs:
        for dirpath, _dirnames, filenames in os.walk(root):
            for name in sorted(filenames):
                if name.lower().endswith(_EXTENSIONS):
                    yield os.path.join(dirpath, name)


def _normalise(name: str) -> str:
    keep = [c for c in name.lower() if c.isalnum()]
    return "".join(keep)


def _fc_match(query: str) -> Optional[str]:
    """Ask fontconfig for a file, and check it really is the family we asked for.

    fontconfig always answers: ask for a family that does not exist and it
    hands back its default font. Silently accepting that would draw a whole
    caption in a font with no Arabic in it, so the family names that come
    back are compared with the request.
    """
    exe = shutil.which("fc-match")
    if not exe:
        return None
    try:
        out = subprocess.run(
            [exe, "-f", "%{family}\t%{file}", query],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    line = out.stdout.strip()
    if not line or "\t" not in line:
        return None
    families, path = line.split("\t", 1)
    if not path or not os.path.exists(path):
        return None
    wanted = _normalise(query.split(":")[0])
    offered = [_normalise(name) for name in families.split(",") if name.strip()]
    if wanted and not any(wanted in name for name in offered):
        return None
    return path


def _scan_for(name: str, bold: bool) -> Optional[str]:
    """Best-effort file lookup by family name, for systems without fontconfig."""
    want = _normalise(name)
    candidates: List[str] = []
    for path in _iter_font_files(font_search_dirs()):
        stem = _normalise(os.path.splitext(os.path.basename(path))[0])
        if want and want in stem:
            candidates.append(path)
    if not candidates:
        return None

    def rank(path: str) -> int:
        stem = _normalise(os.path.splitext(os.path.basename(path))[0])
        score = 0
        if want == stem:
            score += 4
        has_bold = "bold" in stem
        if has_bold == bold:
            score += 2
        for bad in ("italic", "oblique", "condensed", "thin", "light", "black",
                    "extrabold", "semibold", "medium"):
            if bad in stem:
                score -= 1
        return -score

    candidates.sort(key=rank)
    return candidates[0]


def resolve_font(name: str, bold: bool = False) -> str:
    """Return a font file path for a family name (or a path passed straight through)."""
    if not name:
        raise FontError("empty font name")
    if os.path.sep in name or name.lower().endswith(_EXTENSIONS):
        if os.path.exists(name):
            return name
        raise FontError(f"font file not found: {name}")

    query = name + (":bold" if bold else "")
    path = _fc_match(query)
    if path:
        return path
    path = _scan_for(name, bold)
    if path:
        return path
    raise FontError(
        "could not find a font called %r. Install it, pass --font-file, or "
        "list what is available with: sutur fonts" % name
    )


# --------------------------------------------------------------------------
# font file parsing
# --------------------------------------------------------------------------


def _read_tables(data: bytes) -> Dict[str, tuple]:
    base = 0
    if data[:4] == b"ttcf":
        # font collection: read the first face
        base = struct.unpack(">I", data[12:16])[0]
    num_tables = struct.unpack(">H", data[base + 4:base + 6])[0]
    tables: Dict[str, tuple] = {}
    for i in range(num_tables):
        rec = base + 12 + 16 * i
        tag = data[rec:rec + 4].decode("latin-1")
        offset, length = struct.unpack(">II", data[rec + 8:rec + 16])
        tables[tag] = (offset, length)
    return tables


def _u16(data: bytes, tables: Dict[str, tuple], tag: str, offset: int) -> int:
    start = tables[tag][0] + offset
    return struct.unpack(">H", data[start:start + 2])[0]


def _s16(data: bytes, tables: Dict[str, tuple], tag: str, offset: int) -> int:
    start = tables[tag][0] + offset
    return struct.unpack(">h", data[start:start + 2])[0]


def _cmap_codepoints(data: bytes, tables: Dict[str, tuple]) -> Set[int]:
    if "cmap" not in tables:
        return set()
    base = tables["cmap"][0]
    count = struct.unpack(">H", data[base + 2:base + 4])[0]
    chosen = None
    for i in range(count):
        rec = base + 4 + 8 * i
        platform, encoding, offset = struct.unpack(">HHI", data[rec:rec + 8])
        fmt = struct.unpack(">H", data[base + offset:base + offset + 2])[0]
        sub = base + offset
        if platform == 3 and encoding == 10 and fmt == 12:
            chosen = (12, sub)
        elif platform == 3 and encoding == 1 and fmt == 4 and chosen is None:
            chosen = (4, sub)
        elif platform == 0 and fmt in (4, 12) and chosen is None:
            chosen = (fmt, sub)
    if chosen is None:
        return set()

    fmt, sub = chosen
    points: Set[int] = set()
    if fmt == 4:
        seg_x2 = struct.unpack(">H", data[sub + 6:sub + 8])[0]
        seg = seg_x2 // 2
        ends_at = sub + 14
        starts_at = ends_at + seg_x2 + 2
        for i in range(seg):
            end = struct.unpack(">H", data[ends_at + 2 * i:ends_at + 2 * i + 2])[0]
            start = struct.unpack(">H", data[starts_at + 2 * i:starts_at + 2 * i + 2])[0]
            if start == 0xFFFF and end == 0xFFFF:
                continue
            if end >= start:
                points.update(range(start, end + 1))
    else:
        groups = struct.unpack(">I", data[sub + 12:sub + 16])[0]
        for i in range(groups):
            rec = sub + 16 + 12 * i
            start, end, _gid = struct.unpack(">III", data[rec:rec + 12])
            points.update(range(start, end + 1))
    return points


def _name_string(data: bytes, tables: Dict[str, tuple], name_id: int) -> Optional[str]:
    if "name" not in tables:
        return None
    base = tables["name"][0]
    count = struct.unpack(">H", data[base + 2:base + 4])[0]
    storage = base + struct.unpack(">H", data[base + 4:base + 6])[0]
    fallback = None
    for i in range(count):
        rec = base + 6 + 12 * i
        platform, encoding, language, nid, length, offset = struct.unpack(
            ">HHHHHH", data[rec:rec + 12]
        )
        if nid != name_id:
            continue
        raw = data[storage + offset:storage + offset + length]
        if platform == 3 and encoding in (1, 10):
            try:
                text = raw.decode("utf-16-be")
            except UnicodeDecodeError:
                continue
            if language == 0x409:
                return text
            fallback = fallback or text
        elif platform == 1 and encoding == 0:
            fallback = fallback or raw.decode("latin-1")
    return fallback


@dataclass
class Face:
    """A font file plus the numbers that decide its rendered size."""

    path: str
    family: str
    units_per_em: int
    ascender: int
    descender: int
    codepoints: Set[int] = field(default_factory=set, repr=False)

    @property
    def scale(self) -> float:
        """Multiplier from ASS ``Fontsize`` to rendered em size in pixels."""
        span = self.ascender - self.descender
        if span <= 0:
            return 1.0
        return self.units_per_em / span

    def em_px(self, font_size: float) -> float:
        """Pixel size to hand a text engine so it matches libass."""
        return float(font_size) * self.scale

    def has(self, char: str) -> bool:
        if not self.codepoints:
            return True
        return ord(char) in self.codepoints

    def covers(self, script: str = "arabic") -> bool:
        """True when this face can actually set text in ``script``.

        A font that lacks the script is the worst case for a caption tool:
        libass quietly substitutes another font and draws it at the wrong
        size, so the captions come out with two sizes and the widths are
        meaningless. The test is every letter of the script's sample, not one
        of them: a face that carries half the letters is not a face for the
        script.
        """
        if not self.codepoints:
            return True
        sample = SAMPLE.get(script)
        if not sample:
            return True
        return all(ord(char) in self.codepoints for char in sample)

    @property
    def covers_arabic(self) -> bool:
        """True when this face can actually set Arabic text."""
        return self.covers("arabic")

    def missing(self, text: str) -> List[str]:
        """Characters in ``text`` the font has no glyph for, in order, deduped."""
        if not self.codepoints:
            return []
        seen: List[str] = []
        for ch in text:
            if ch.isspace():
                continue
            if ord(ch) not in self.codepoints and ch not in seen:
                seen.append(ch)
        return seen


_CACHE: Dict[tuple, Face] = {}


def load_face(path_or_family: str, bold: bool = False) -> Face:
    """Load a :class:`Face` from a file path or a font family name."""
    path = resolve_font(path_or_family, bold=bold)
    key = (os.path.realpath(path), os.path.getmtime(path))
    cached = _CACHE.get(key)
    if cached is not None:
        return cached

    with open(path, "rb") as handle:
        data = handle.read()
    try:
        tables = _read_tables(data)
    except (struct.error, IndexError) as exc:  # pragma: no cover - broken file
        raise FontError(f"cannot read font file {path}: {exc}") from exc
    if "head" not in tables or "hhea" not in tables:
        raise FontError(f"{path} is not a usable TrueType/OpenType font")

    upm = _u16(data, tables, "head", 18)
    ascender = _s16(data, tables, "hhea", 4)
    descender = _s16(data, tables, "hhea", 6)
    if ascender - descender <= 0:
        # damaged hhea: fall back to the OS/2 windows metrics
        ascender = _u16(data, tables, "OS/2", 74)
        descender = -_u16(data, tables, "OS/2", 76)

    family = _name_string(data, tables, 1) or os.path.splitext(os.path.basename(path))[0]
    face = Face(
        path=path,
        family=family,
        units_per_em=upm or 1000,
        ascender=ascender,
        descender=descender,
        codepoints=_cmap_codepoints(data, tables),
    )
    _CACHE[key] = face
    return face


def _faces_for(families: Sequence[str], bold: bool, script: str = _DEFAULT_SCRIPT) -> List[Face]:
    """The installed faces from ``families`` that can set ``script``, in order."""
    faces: List[Face] = []
    seen = set()
    for family in families:
        try:
            face = load_face(family, bold=bold)
        except FontError:
            continue
        if not face.covers(script):
            continue
        key = os.path.realpath(face.path)
        if key in seen:
            continue
        seen.add(key)
        faces.append(face)
    return faces


def families_for_script(script: str) -> Sequence[str]:
    """The families sutur tries first for one script."""
    return SCRIPT_FAMILIES.get(script, SCRIPT_FAMILIES[_DEFAULT_SCRIPT])


def list_script_fonts(script: str) -> List[str]:
    """Family names of the fonts on this machine that claim one script."""
    if script == "arabic":
        # keep the Arabic path on its own function: it is what 0.1.x used and
        # what callers may already be patching or overriding
        return list_arabic_fonts()
    language = language_of(script)
    if not language:
        return []
    return _fc_list_language(language)


def candidate_faces(bold: bool = True, text: str = "") -> List[Face]:
    """Every face worth choosing for ``text``, in three tiers.

    Tier one is type drawn for the caption's script; tier two is a general
    face that happens to carry the script's letters; tier three is whatever
    fontconfig says this machine has for the script's language. The tiers stay
    apart because 0.1.5 settled that question for Arabic: a general face draws
    the whole line at one size but sets the script like an afterthought, and
    the script is the caption. A later tier is only reached when the earlier
    one has no installed face at all.
    """
    script = caption_script(text) if text else _DEFAULT_SCRIPT
    faces = _faces_for(families_for_script(script), bold, script)
    if faces:
        return faces
    faces = _faces_for(COVERING_FAMILIES, bold, script)
    if faces:
        return faces
    return _faces_for(list_script_fonts(script), bold, script)


def load_default_face(bold: bool = True, text: str = "") -> Face:
    """The font to set this text in: the one that borrows the fewest glyphs.

    Every candidate face is scored on how many of the file's own characters it
    has no glyph for, and the lowest score wins. Ties go to the earlier family
    in the tier list, so a face drawn for the script wins over another face
    that misses exactly as much.

    Scoring the file is what stops one line from deciding the font for all of
    them. 0.1.6 asked whether a face covered *every* character, so a single
    emoji sent the whole file to the next family down - and if that was Noto
    Sans Arabic, which has no Latin, every Latin run in the file was then a
    borrowed glyph at roughly twice the caption size, including URLs. One
    emoji now costs one borrowed glyph on the one line that carries it, and
    :func:`sutur.cli` names the cue it lands on.

    With no text the first candidate is returned: there is nothing to score
    yet, and the order already says which face is wanted.
    """
    script = caption_script(text) if text else _DEFAULT_SCRIPT
    faces = candidate_faces(bold, text)
    if not faces:
        raise FontError(
            "no %s font found on this machine. Install one (for example "
            "fonts-noto-core on Debian/Ubuntu) or pass --font-file path/to/font.ttf"
            % script_name(script)
        )
    if not text:
        return faces[0]

    def score(item):
        index, face = item
        return (len(face.missing(text)), index)

    return min(enumerate(faces), key=score)[1]


def _fc_list_language(language: str) -> List[str]:
    """Family names fontconfig reports for one language tag."""
    exe = shutil.which("fc-list")
    if not exe:
        return []
    try:
        out = subprocess.run(
            [exe, ":lang=%s" % language, "family"],
            capture_output=True,
            text=True,
            timeout=15,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return []
    if not out.stdout.strip():
        return []
    families = set()
    for line in out.stdout.splitlines():
        name = line.split(",")[0].strip()
        if name:
            families.add(name)
    return sorted(families)


def list_arabic_fonts() -> List[str]:
    """Family names of fonts on this machine that claim Arabic coverage."""
    return _fc_list_language("ar")


def coverage_report(face: Face, text: str) -> Sequence[str]:
    """Characters used in ``text`` that ``face`` cannot draw."""
    return face.missing(text)
