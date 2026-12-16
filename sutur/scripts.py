"""Which script a caption is written in, without ICU.

sutur started as an Arabic tool and every choice it made - the font, the
direction marker, the word breaking - assumed Arabic. 2.0.0 makes the same
choices per caption, so it needs to know what script a caption is in. That
question has a heavy answer (Unicode's Script property, a UCD table that
changes with every Unicode release) and a light one, which is what this module
does: a table of the ranges for the scripts sutur claims to support, and
``unicodedata`` for everything that is not a letter.

Two rules keep the light answer honest:

* Only scripts sutur has a font list and a test for are named. Anything else
  comes back as ``"other"``, which is a script sutur says nothing about - the
  caller reports it rather than guessing.
* Punctuation, digits, symbols and spaces are ``"common"``. They belong to no
  script, and treating them as one is how a caption of "12.5%" ends up
  deciding the font for a whole file.

The script of a caption (:func:`caption_script`) is the script sutur sets the
caption in. Arabic wins whenever it is present at all, because that is the
script this library exists for and a line of Arabic set in a Latin face looks
like an afterthought. Otherwise the script with the most characters wins.
"""

from __future__ import annotations

import unicodedata
from typing import Dict, List, Tuple

__all__ = [
    "SAMPLE",
    "SCRIPT_NAMES",
    "SCRIPT_LANGUAGES",
    "RTL_SCRIPTS",
    "NO_SPACE_SCRIPTS",
    "DICTIONARY_SCRIPTS",
    "script_of",
    "scripts_in",
    "caption_script",
    "script_name",
    "language_of",
    "is_rtl_script",
    "is_cjk",
    "has_word_spaces",
    "needs_dictionary",
]

#: A letter or two from every script sutur can set. A face has to draw all of
#: them before it counts as a face for that script: a font that carries one
#: Arabic letter and substitutes the rest is worse than one that admits it
#: cannot set Arabic at all.
SAMPLE: Dict[str, str] = {
    "arabic": "ابتثجحخدذرزسشصضطظعغفقكلمنهوي",
    "hebrew": "אבגדהוזחטיכלמנסעפצקרשת",
    "devanagari": "कखगघचछजझटठडढतथदधनपफबभमयरलवशषसह",
    "cyrillic": "АБВГДЕЖЗИЙКЛМНОПРСТУФХЦЧШЩЭЮЯабвгдежзийклмнопрстуфхцчшщэюя",
    "greek": "ΑΒΓΔΕΖΗΘΙΚΛΜΝΞΟΠΡΣΤΥΦΧΨΩαβγδεζηθικλμνξοπρστυφχψω",
    "latin": "abcdefghijklmnopqrstuvwxyz",
    "han": "的一是不了人我在有他这中大来上国个到说",
    "kana": "あいうえおかきくけこアイウエオカキクケコ",
    "hangul": "가나다라마바사아자차카타파하",
    "thai": "กขคงจฉชซญดตถทธนบปผพฟภมยรลวศสหอฮ",
}

#: How a script is named in a warning or an error message.
SCRIPT_NAMES: Dict[str, str] = {
    "arabic": "Arabic",
    "hebrew": "Hebrew",
    "devanagari": "Devanagari",
    "cyrillic": "Cyrillic",
    "greek": "Greek",
    "latin": "Latin",
    "han": "Han",
    "kana": "Kana",
    "hangul": "Hangul",
    "thai": "Thai",
    "other": "unrecognised",
}

#: Language tag for ``fc-list :lang=``, used to ask fontconfig what this
#: machine has for a script when none of the families sutur knows are here.
SCRIPT_LANGUAGES: Dict[str, str] = {
    "arabic": "ar",
    "hebrew": "he",
    "devanagari": "hi",
    "cyrillic": "ru",
    "greek": "el",
    "latin": "en",
    "han": "zh",
    "kana": "ja",
    "hangul": "ko",
    "thai": "th",
}

#: Scripts written right to left. Used only for reporting: the direction of a
#: line comes from the Unicode bidi classes in :mod:`sutur.breaks`, not from
#: this set.
RTL_SCRIPTS = frozenset({"arabic", "hebrew"})

#: Scripts that do not put a space between words, so a caption in them cannot
#: be broken on spaces.
NO_SPACE_SCRIPTS = frozenset({"han", "kana", "thai"})

#: Scripts whose line breaks fall inside words, at syllable or word
#: boundaries that only a dictionary or ICU's break iterator knows. sutur
#: breaks these per character and says so; it does not claim word breaking.
DICTIONARY_SCRIPTS = frozenset({"thai"})

#: Code point ranges per script. Only the scripts sutur supports appear here;
#: everything else is "other".
_RANGES: Tuple[Tuple[str, Tuple[Tuple[int, int], ...]], ...] = (
    ("latin", ((0x0041, 0x005A), (0x0061, 0x007A), (0x00AA, 0x00AA),
               (0x00BA, 0x00BA), (0x00C0, 0x02AF), (0x1D00, 0x1D7F),
               (0x1E00, 0x1EFF), (0x2C60, 0x2C7F), (0xA720, 0xA7FF),
               (0xFB00, 0xFB06), (0xFF21, 0xFF3A), (0xFF41, 0xFF5A))),
    ("greek", ((0x0370, 0x03FF), (0x1F00, 0x1FFF), (0x1D200, 0x1D245))),
    ("cyrillic", ((0x0400, 0x052F), (0x1C80, 0x1C8F), (0x2DE0, 0x2DFF),
                  (0xA640, 0xA69F), (0xFE2E, 0xFE2F))),
    ("hebrew", ((0x0591, 0x05F4), (0xFB1D, 0xFB4F))),
    ("arabic", ((0x0600, 0x06FF), (0x0750, 0x077F), (0x0870, 0x08FF),
                (0xFB50, 0xFDFF), (0xFE70, 0xFEFF))),
    ("devanagari", ((0x0900, 0x097F), (0x1CD0, 0x1CFF), (0xA8E0, 0xA8FF))),
    ("thai", ((0x0E00, 0x0E7F),)),
    ("hangul", ((0x1100, 0x11FF), (0x3130, 0x318F), (0xA960, 0xA97F),
                (0xAC00, 0xD7FF))),
    ("kana", ((0x3040, 0x309F), (0x30A0, 0x30FF), (0x31F0, 0x31FF),
              (0xFF66, 0xFF9F), (0x1B000, 0x1B0FF))),
    ("han", ((0x2E80, 0x2EFF), (0x3400, 0x4DBF), (0x4E00, 0x9FFF),
             (0xF900, 0xFAFF), (0x20000, 0x2FA1F))),
)


def script_of(char: str) -> str:
    """The script one character belongs to.

    Punctuation, digits, symbols, spaces and the invisible bidi controls are
    ``"common"``: they are the same in every script and must not decide which
    script a caption is in. A letter from a script sutur has no table for is
    ``"other"``, which the caller reports rather than treats as covered.
    """
    if not char:
        return "common"
    category = unicodedata.category(char)
    if category[0] in ("P", "S", "Z", "N", "C"):
        return "common"
    code = ord(char)
    for name, ranges in _RANGES:
        for start, end in ranges:
            if start <= code <= end:
                return name
    return "other"


def scripts_in(text: str) -> List[str]:
    """Scripts the text is written in, in the order they first appear."""
    seen: List[str] = []
    for char in text:
        name = script_of(char)
        if name != "common" and name not in seen:
            seen.append(name)
    return seen


def caption_script(text: str) -> str:
    """The script to set this caption in.

    Arabic when the caption carries any Arabic at all: the point of the
    library is that a mixed Arabic and Latin line comes out on one face drawn
    for Arabic, at one size, so Arabic outranks a longer run of Latin. With no
    Arabic, the script with the most characters wins, ties going to whichever
    appears first. A caption of nothing but punctuation falls back to Arabic,
    which is what this library is for and what 0.1.x always assumed.
    """
    counts: Dict[str, int] = {}
    order: List[str] = []
    for char in text:
        name = script_of(char)
        if name == "common":
            continue
        if name not in counts:
            counts[name] = 0
            order.append(name)
        counts[name] += 1
    if not counts:
        return "arabic"
    if "arabic" in counts:
        return "arabic"
    return max(order, key=lambda name: (counts[name], -order.index(name)))


def script_name(script: str) -> str:
    return SCRIPT_NAMES.get(script, script)


def language_of(script: str) -> str:
    """The ``fc-list :lang=`` tag for a script."""
    return SCRIPT_LANGUAGES.get(script, "")


def is_rtl_script(script: str) -> bool:
    return script in RTL_SCRIPTS


def is_cjk(script: str) -> bool:
    return script in ("han", "kana", "hangul")


def has_word_spaces(script: str) -> bool:
    """True when this script puts spaces between its words."""
    return script not in NO_SPACE_SCRIPTS


def needs_dictionary(script: str) -> bool:
    """True when breaking this script into words needs a dictionary or ICU."""
    return script in DICTIONARY_SCRIPTS
