"""Translate a subtitle file with Argos, locally, and re-break the lines.

The timings are the original's and they do not move. A translated line is
usually a different length from the line it replaces, so it is wrapped again
with the same engine that wraps every other caption, in the face the
translation's own characters need. Nothing is squeezed into the original's
line breaks.

Argos runs on the machine with no account and no key. The language packages
download once (tens to a couple of hundred megabytes) and after that nothing
leaves the computer.
"""

from __future__ import annotations

import re
from typing import Callable, Dict, List, Optional, Sequence, Tuple

from .subtitles import Cue

__all__ = [
    "INSTALL_HINT",
    "load_terms",
    "TermGlossary",
    "TranslateError",
    "have_engine",
    "installed_pairs",
    "ensure_pair",
    "translate_text",
    "translate_cues",
]

INSTALL_HINT = 'pip install "sutur[translate]"'


class TranslateError(RuntimeError):
    """Translation cannot run: no engine, no language package, or no path."""


def have_engine() -> bool:
    """Are the two libraries the engine needs importable?"""
    try:
        import ctranslate2  # noqa: F401
        import sentencepiece  # noqa: F401
    except Exception:
        return False
    return True


def _require_engine() -> None:
    if not have_engine():
        raise TranslateError(
            "translation needs the optional engine, which is not installed: %s\n"
            "It runs on your own machine, with no account and no key, and "
            "nothing else in sutur needs it." % INSTALL_HINT
        )


def installed_pairs() -> set:
    """The ``(from, to)`` language packages already on this machine."""
    from . import ct2

    return ct2.installed_pairs()


def ensure_pair(
    source: str,
    target: str,
    allow_download: bool = True,
    on_progress: Optional[Callable[[str], None]] = None,
) -> None:
    """Make sure a translation path from ``source`` to ``target`` exists.

    A direct package is used when there is one; otherwise the path goes through
    English, which is how the Arabic to French, Spanish and German packages are
    laid out.
    """
    from . import ct2

    _require_engine()
    try:
        ct2.ensure_pair(source, target, allow_download=allow_download, on_progress=on_progress)
    except ct2.EngineError as exc:
        raise TranslateError(str(exc)) from None


def translate_text(
    text: str,
    source: str,
    target: str,
    glossary: Optional[TermGlossary] = None,
) -> str:
    """One piece of text, through the engine on this machine.

    With a glossary the source terms are masked before the engine sees them and
    written in as the target terms afterwards, so a name comes out the way the
    list says rather than the way the engine guessed.
    """
    from . import ct2

    if source == target or not text.strip():
        return text
    _require_engine()
    masked = glossary.mask(text) if glossary else text
    try:
        out = ct2.translate_text(masked, source, target)
    except ct2.EngineError as exc:
        raise TranslateError(str(exc)) from None
    if glossary:
        out = glossary.unmask(out)
    return out


def translate_cues(
    cues: Sequence[Cue],
    source: str,
    target: str,
    measurer_for: Callable[[str], object],
    max_width: float,
    max_lines: int = 3,
    glossary: Optional[TermGlossary] = None,
) -> Tuple[List[Cue], List[str], int]:
    """Translate each cue, re-break it, and split it when it outgrows the frame.

    The timing of the cue as a whole does not move: a translated cue that needs
    more lines than ``max_lines`` becomes consecutive cues whose durations
    divide the original span in proportion to how much text each one carries.

    Returns the cues for the subtitle file, the translated text of each original
    cue (unsplit, for the Word file), and how many cues were split.
    """
    from .breaks import normalize, wrap_report

    translated: List[Cue] = []
    texts: List[str] = []
    splits = 0
    for cue in cues:
        text = " ".join(cue.lines).strip()
        if not text:
            translated.append(Cue(cue.start, cue.end, cue.lines))
            texts.append("")
            continue
        out = normalize(translate_text(text, source, target, glossary=glossary))
        texts.append(out)
        measurer = measurer_for(out)
        lines = wrap_report(out, measurer, max_width).lines or [out]
        if len(lines) <= max_lines:
            translated.append(Cue(cue.start, cue.end, lines))
            continue

        chunks = [lines[index : index + max_lines] for index in range(0, len(lines), max_lines)]
        weights = [max(measurer.width(" ".join(chunk)), 1.0) for chunk in chunks]
        total = sum(weights)
        span = max(cue.end - cue.start, 0.0)
        clock = cue.start
        for index, chunk in enumerate(chunks):
            if index == len(chunks) - 1:
                end = cue.end
            else:
                end = min(cue.end, clock + span * weights[index] / total)
            translated.append(Cue(clock, max(end, clock + 0.2), chunk))
            clock = end
        splits += 1
    return translated, texts, splits


def load_terms(path: str) -> List[Tuple[str, str]]:
    """Read ``source = target`` pairs, one per line.

    Blank lines and lines starting with ``#`` are skipped. A line without an
    ``=`` is an error with the line number, because silently ignoring it would
    leave a name translating the wrong way with nothing to show for it.
    """
    terms: List[Tuple[str, str]] = []
    with open(path, encoding="utf-8") as handle:
        for number, line in enumerate(handle, 1):
            stripped = line.strip()
            if not stripped or stripped.startswith("#"):
                continue
            if "=" not in stripped:
                raise TranslateError(
                    "%s line %d has no '=' in it: %s" % (path, number, stripped)
                )
            source, target = stripped.split("=", 1)
            source, target = source.strip(), target.strip()
            if not source:
                raise TranslateError("%s line %d has nothing before the '='" % (path, number))
            terms.append((source, target))
    return terms


def _is_word_character(character: str) -> bool:
    return character.isalnum() or character == "_"


def _whole_term_pattern(term: str) -> "re.Pattern[str]":
    """A case-sensitive whole-term match, with no reliance on \\b.

    Arabic has no word boundary for \\b to find, so the boundaries are checked
    by hand: the character before and after must not be a letter or a digit.
    """
    return re.compile(r"(?<![^\W_])" + re.escape(term) + r"(?![^\W_])")


class TermGlossary:
    """Masks the source terms before the engine sees them, writes the targets in after.

    Masking is what makes a name come out right every time: the engine never
    gets a chance to guess at it. The mask is a plain ASCII token, because that
    survives translation far more reliably than anything exotic, and it is
    matched case-insensitively afterwards in case the engine changes its case.
    """

    def __init__(self, terms: Sequence[Tuple[str, str]]):
        self.terms = [(source, target) for source, target in terms if source]
        self._tokens: Dict[str, str] = {}
        self._patterns = [
            (_whole_term_pattern(source), target) for source, target in self.terms
        ]

    def __bool__(self) -> bool:
        return bool(self.terms)

    def mask(self, text: str) -> str:
        """Replace each source term with a token the engine will carry through."""
        masked = text
        self._tokens = {}
        for index, (source, _target) in enumerate(self.terms):
            pattern = _whole_term_pattern(source)
            if not pattern.search(masked):
                continue
            token = "SUTURTERM%dX" % index
            self._tokens[token] = self.terms[index][1]
            masked = pattern.sub(token, masked)
        return masked

    def unmask(self, text: str) -> str:
        """Write the target terms in, whatever the engine did to the tokens."""
        restored = text
        for token, target in self._tokens.items():
            pattern = re.compile(r"S\s*U\s*T\s*U\s*R\s*T\s*E\s*R\s*M\s*" +
                                 token[len("SUTURTERM"):-1] + r"\s*X", re.IGNORECASE)
            restored = pattern.sub(target, restored)
        # a term the engine left in the source language is replaced as well
        for pattern, target in self._patterns:
            restored = pattern.sub(target, restored)
        return restored

    def apply(self, text: str) -> str:
        """The after-pass on its own: whole-term, case-sensitive."""
        result = text
        for pattern, target in self._patterns:
            result = pattern.sub(target, result)
        return result
