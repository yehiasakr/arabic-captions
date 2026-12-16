"""Break a caption into lines that fit a real frame, in any script.

The rules, in order of importance:

* Never break inside a word. Arabic letters join, so a mid-word break shows a
  torn glyph as well as a broken reading.
* Measure the line, do not count its characters. ``12.5%`` and ``BNP Paribas``
  are much narrower than their character counts suggest, and a joined Arabic
  word is roughly half the width of the same letters drawn separately.
* Keep closing punctuation off the start of a line and opening punctuation off
  the end, so ``،`` and ``؟`` never begin a line.
* Balance the lines. A two-line caption of 60% / 40% reads better than one
  full line and one orphan, so the wrap is chosen by minimising the raggedness
  of the whole block rather than filling each line greedily.

Every script with spaces between its words goes through all four rules.
Scripts without spaces - Chinese, Japanese, Thai - cannot be broken on spaces
at all, so they take a different path: :func:`break_unspaced` breaks them
between characters, which is how a CJK caption is set. Thai breaks between
characters too, but its words do not end there, so sutur says so rather than
claiming a word break it cannot make.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from typing import List, Optional, Sequence

from .widths import Measurer
from .scripts import (
    caption_script,
    is_rtl_script,
    needs_dictionary,
    script_of,
)

__all__ = [
    "text_direction",
    "is_rtl",
    "has_rtl",
    "mixes_directions",
    "wrap",
    "wrap_report",
    "WrapResult",
    "tokenize",
    "normalize",
    "break_unspaced",
    "NO_LINE_START",
    "NO_LINE_END",
]

#: Characters that must never begin a line. The last group is CJK: a caption
#: in Chinese or Japanese is broken between characters, and the characters
#: that may not open a line there are the ones Unicode calls closing
#: punctuation (kinsoku shori).
NO_LINE_START = set(
    "،؛؟!:.,;٪%»)]}…”’۔"
    "。、，．！？：；）〕〗〙〛」』】〉》…‥ー々〻"
)
#: Characters that must never end a line. The Spanish openers are here so a
#: break can never come between \u00bf or \u00a1 and the word they open, even when
#: the writer left a space after them.
NO_LINE_END = set("«([{“‘（「『【〔〖〘〚〈《¿¡")

#: Tokens that belong to the number before them ("12.5 %").
_ATTACHED = {"%", "٪", "‰"}

#: Spaces that are only there for width: a figure space, a thin space, a tab.
#: The no-break spaces are deliberately not here. French puts a narrow no-break
#: space (U+202F) before ! ? : ; and inside guillemets, and collapsing that to a
#: plain space would let a line break where the writer forbade it.
_SPACES = {"\u2007": " ", "\u2009": " ", "\t": " "}

#: Runs of plain spaces inside a line, which a caption always collapses.
_PLAIN_RUN = re.compile(r" +")


def normalize(text: str) -> str:
    """Collapse whitespace the way a caption needs it: single spaces, no runs.

    Only plain spaces collapse. A no-break space (U+00A0) or a narrow no-break
    space (U+202F) stays in the line and stays inside its token, so nothing is
    ever broken across it.
    """
    for source, target in _SPACES.items():
        text = text.replace(source, target)
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = text.replace("\u2028", "\n").replace("\u2029", "\n")
    lines = [_PLAIN_RUN.sub(" ", part).strip(" ") for part in text.split("\n")]
    return "\n".join(lines).strip()


def glues_latin_phrases(text: str) -> bool:
    """True when the words of a Latin run in this text must stay together.

    A Latin name inside an Arabic or Hebrew caption is one thing: "BNP
    Paribas" is a name, and breaking between its two words is wrong. In a
    caption that is itself Latin - English, French, German, Spanish - or
    Cyrillic or Greek, the Latin words are the caption, and gluing them would
    make the whole sentence one unbreakable token that the oversized path then
    cuts in half. 0.1.7 and 2.0.0 glued unconditionally, which is why a German
    compound caption came out as "Die Geschwindigkeitsbegr" / "enzung".
    """
    return is_rtl_script(caption_script(text))


def tokenize(text: str, glue_latin: Optional[bool] = None) -> List[str]:
    """Split one line into unbreakable tokens.

    Punctuation that cannot start a line is glued to the token before it, and
    a token that ends with an opening mark is glued to the one after, so the
    breaker never has to make an illegal choice.

    ``glue_latin`` decides whether consecutive Latin words become one token.
    ``None`` asks :func:`glues_latin_phrases`, which keeps them together only
    inside a right-to-left caption, where they are an embedded foreign name.
    """
    if glue_latin is None:
        glue_latin = glues_latin_phrases(text)
    raw = [token for token in normalize(text).split(" ") if token]
    tokens: List[str] = []
    for token in raw:
        glue = False
        if tokens:
            if glue_latin and _is_latin(tokens[-1][-1]) and _is_latin(token[0]):
                # a Latin name is one thing inside an Arabic or Hebrew caption
                glue = True
            elif token[0] in NO_LINE_START:
                glue = True
            elif tokens[-1][-1] in NO_LINE_END:
                glue = True
            elif token in _ATTACHED:
                glue = True
        if glue:
            tokens[-1] = tokens[-1] + " " + token
        else:
            tokens.append(token)
    return tokens


@dataclass
class WrapResult:
    """Lines plus anything the breaker had to compromise on."""

    lines: List[str] = field(default_factory=list)
    broken_words: List[str] = field(default_factory=list)
    widths: List[float] = field(default_factory=list)
    #: Scripts in the text whose word boundaries need a dictionary (Thai).
    #: Their lines were broken between characters, which can cut a word.
    dictionary_scripts: List[str] = field(default_factory=list)

    def __iter__(self):
        return iter(self.lines)

    def __len__(self) -> int:
        return len(self.lines)

    def __getitem__(self, item):
        return self.lines[item]

    @property
    def notes(self) -> List[str]:
        notes: List[str] = []
        if self.broken_words:
            notes.append(
                "%d word(s) were wider than the frame and had to be split: %s"
                % (len(self.broken_words), ", ".join(self.broken_words[:3]))
            )
        for script in self.dictionary_scripts:
            notes.append(
                "%s has no spaces between words; it was broken between "
                "characters, which can split a word. 2.0.0 does not ship %s "
                "word breaking: it needs a dictionary or ICU"
                % (script.capitalize(), script)
            )
        return notes


def text_direction(text: str) -> str:
    """``"rtl"`` or ``"ltr"`` for a line, from its first strong character.

    This is the rule bidi itself uses to pick a paragraph direction, and it is
    the one that matters here: a line that opens with an Arabic word is an
    Arabic line even when it carries more Latin letters than Arabic ones
    ("تقارير BNP Paribas تتوقع" has ten Latin letters and fewer Arabic ones,
    and still reads right to left). Counting instead would leave that line
    without a direction marker, which is exactly how it came out mirrored.
    """
    for char in text:
        bidi = unicodedata.bidirectional(char)
        if bidi in ("R", "AL"):
            return "rtl"
        if bidi == "L":
            return "ltr"
    for char in text:
        if unicodedata.bidirectional(char) == "AN":
            return "rtl"
    return "ltr"


def is_rtl(text: str) -> bool:
    return text_direction(text) == "rtl"


def has_rtl(text: str) -> bool:
    """True when the line carries any right-to-left text at all.

    This is the test for "is this an Arabic caption line", and it is not the
    same question as "which way does it read". A wrapped caption can put the
    tail of a Latin name at the start of a line - "Paribas تتوقع تعافيًا" -
    and that line is still an Arabic line: without the direction marker it is
    laid out left to right and the Arabic reads backwards.
    """
    for char in text:
        if unicodedata.bidirectional(char) in ("R", "AL", "AN"):
            return True
    return False


def mixes_directions(text: str) -> bool:
    """True when one line carries both right-to-left and left-to-right words.

    libass lays such a line out in logical order on the builds we tested, so
    the words come out mirrored. sutur cannot order the runs without placing
    them itself, so it says so instead of shipping a caption that reads
    backwards.
    """
    has_rtl = False
    has_ltr = False
    for char in text:
        bidi = unicodedata.bidirectional(char)
        if bidi in ("R", "AL"):
            has_rtl = True
        elif bidi == "L":
            has_ltr = True
        if has_rtl and has_ltr:
            return True
    return False


def _is_latin(char: str) -> bool:
    return unicodedata.bidirectional(char) == "L"


def _is_combining(char: str) -> bool:
    return unicodedata.combining(char) != 0 or char in "\u200c\u200d"


def _needs_character_breaking(paragraph: str) -> bool:
    """True for a run with no spaces in a script that does not use them.

    A caption in Chinese, Japanese or Thai has nothing to break on, so the
    word rules do not apply and the line has to be cut between characters.
    """
    if " " in paragraph:
        return False
    for char in paragraph:
        if script_of(char) in ("han", "kana", "thai"):
            return True
    return False


def break_unspaced(text: str, measurer: Measurer, max_width: float) -> List[str]:
    """Break a caption in a script without spaces between characters.

    Chinese and Japanese are set this way: a line may end after almost any
    character, so the line is filled to the frame and cut. The exceptions are
    the closing marks that may not open a line, and they are handled by
    pulling the character before them down with them.

    Thai goes through the same loop, and that is a compromise: Thai has word
    boundaries inside a run of characters and only a dictionary or ICU knows
    where they are. The caller is told through :attr:`WrapResult.notes`.
    """
    lines: List[str] = []
    current = ""
    for char in text:
        if not current:
            current = char
            continue
        if measurer.width(current + char) <= max_width:
            current += char
            continue
        # It does not fit, so the line ends before it - unless this character
        # may not open a line, in which case the one before it comes too.
        if (
            char in NO_LINE_START
            and len(current) > 1
            and measurer.width(current[-1] + char) <= max_width
        ):
            lines.append(current[:-1])
            current = current[-1] + char
        else:
            lines.append(current)
            current = char
    if current:
        lines.append(current)
    return lines or [text]


#: Characters a break may follow inside one unbreakable token. A URL is the
#: case that matters: https://example.com/reports/2026 is far easier to read
#: broken after a slash than broken after "https:/".
_NATURAL_BREAKS = frozenset("/-._=&?#%,;:")


def _natural_cut(chunk: str) -> int:
    """Where to cut ``chunk`` so the break lands after a natural point.

    Returns an index into ``chunk``, or 0 when there is no natural point in
    its second half: cutting a token in half at a slash helps, cutting it
    three characters in does not.
    """
    floor = len(chunk) // 2
    for index in range(len(chunk) - 1, floor - 1, -1):
        if chunk[index] in _NATURAL_BREAKS:
            return index + 1
    return 0


def _rebalance(chunks: List[str]) -> List[str]:
    """Make sure no piece is a single character.

    A word just over one frame wide used to come out as a full line and one
    stray letter. When a piece is one character, one character moves down from
    the piece before it, which always still fits because that piece was
    already inside the frame.
    """
    pieces = list(chunks)
    for index in range(len(pieces)):
        if len(pieces[index]) >= 2:
            continue
        if index == 0:
            if len(pieces) > 1:
                pieces[1] = pieces[0] + pieces[1]
                pieces[0] = ""
            continue
        if len(pieces[index - 1]) < 2:
            continue
        moved = pieces[index - 1][-1]
        pieces[index - 1] = pieces[index - 1][:-1]
        pieces[index] = moved + pieces[index]
    return [piece for piece in pieces if piece]


def break_oversized(token: str, measurer: Measurer, max_width: float) -> List[str]:
    """Split a single token that is wider than the frame, at character level.

    Only reached when one word cannot fit. The break goes after a slash, a
    hyphen, a dot or an ampersand when there is one in the second half of the
    piece, so a long URL breaks where a reader expects; otherwise it goes at
    the last character that fits. No piece is left a single character long.
    The join between the pieces is still wrong for the word, and that is
    reported to the caller rather than hidden.
    """
    chunks: List[str] = []
    current = ""
    for char in token:
        candidate = current + char
        if current and not _is_combining(char) and measurer.width(candidate) > max_width:
            cut = _natural_cut(current)
            if cut:
                chunks.append(current[:cut])
                current = current[cut:] + char
            else:
                chunks.append(current)
                current = char
        else:
            current = candidate
    if current:
        chunks.append(current)
    chunks = _rebalance(chunks)
    return chunks or [token]


def _wrap_tokens(
    tokens: Sequence[str],
    widths: Sequence[float],
    space_width: float,
    max_width: float,
    last_line_penalty: float,
) -> List[List[int]]:
    """Minimum-raggedness wrap over token indices. Returns [start, end) pairs."""
    count = len(tokens)
    if count == 0:
        return []

    prefix = [0.0] * (count + 1)
    for i, width in enumerate(widths):
        prefix[i + 1] = prefix[i] + width

    def line_width(start: int, end: int) -> float:
        return prefix[end] - prefix[start] + space_width * (end - start - 1)

    infinity = float("inf")
    best = [infinity] * (count + 1)
    previous = [-1] * (count + 1)
    best[0] = 0.0

    for end in range(1, count + 1):
        for start in range(end - 1, -1, -1):
            width = line_width(start, end)
            if width > max_width and end - start > 1:
                break
            slack = (max_width - width) / max_width
            cost = 100.0 * slack * slack
            if end == count and start > 0 and width < 0.4 * max_width:
                cost += last_line_penalty
            total = best[start] + cost
            if total < best[end]:
                best[end] = total
                previous[end] = start

    if best[count] == infinity:  # pragma: no cover - defensive
        return [[i, i + 1] for i in range(count)]

    spans: List[List[int]] = []
    end = count
    while end > 0:
        start = previous[end]
        if start < 0:  # pragma: no cover - defensive
            start = end - 1
        spans.append([start, end])
        end = start
    spans.reverse()
    return spans


def wrap_report(
    text: str,
    measurer: Measurer,
    max_width: float,
    *,
    last_line_penalty: float = 120.0,
) -> WrapResult:
    """Wrap ``text`` into lines no wider than ``max_width`` pixels."""
    max_width = float(max_width)
    if max_width <= 0:
        raise ValueError("max_width must be positive")

    result = WrapResult()
    paragraphs = [p for p in normalize(text).split("\n")]
    all_lines: List[str] = []
    all_widths: List[float] = []

    for paragraph in paragraphs:
        if not paragraph:
            continue
        if _needs_character_breaking(paragraph):
            script = caption_script(paragraph)
            if needs_dictionary(script) and script not in result.dictionary_scripts:
                result.dictionary_scripts.append(script)
            for line in break_unspaced(paragraph, measurer, max_width):
                all_lines.append(line)
                all_widths.append(measurer.width(line))
            continue
        tokens = tokenize(paragraph, glue_latin=glues_latin_phrases(paragraph))
        if not tokens:
            continue

        expanded: List[str] = []
        for token in tokens:
            if measurer.width(token) > max_width:
                result.broken_words.append(token)
                expanded.extend(break_oversized(token, measurer, max_width))
            else:
                expanded.append(token)
        tokens = expanded
        widths = [measurer.width(token) for token in tokens]

        space_width = measurer.width(" ")
        spans = _wrap_tokens(tokens, widths, space_width, max_width, last_line_penalty)
        for start, end in spans:
            line = " ".join(tokens[start:end])
            all_lines.append(line)
            all_widths.append(measurer.width(line))

    result.lines = all_lines
    result.widths = all_widths
    return result


def wrap(
    text: str,
    measurer: Measurer,
    max_width: float,
    *,
    last_line_penalty: float = 120.0,
) -> List[str]:
    """Wrap ``text`` into lines no wider than ``max_width`` pixels."""
    return wrap_report(
        text, measurer, max_width, last_line_penalty=last_line_penalty
    ).lines
