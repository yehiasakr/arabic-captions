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

from typing import Callable, List, Optional, Sequence, Tuple

from .subtitles import Cue

__all__ = [
    "INSTALL_HINT",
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
    try:
        import argostranslate.translate  # noqa: F401
    except Exception:
        return False
    return True


def _engine():
    try:
        import argostranslate.package as packages
        import argostranslate.translate as translate
    except Exception as exc:  # pragma: no cover - the message is the point
        raise TranslateError(
            "translation needs the optional engine, which is not installed: %s\n"
            "It runs on your own machine, with no account and no key, and "
            "nothing else in sutur needs it. (%s)" % (INSTALL_HINT, exc)
        ) from None
    return packages, translate


def _installed(packages) -> set:
    try:
        return {(p.from_code, p.to_code) for p in packages.get_installed_packages()}
    except Exception:
        return set()


def installed_pairs() -> set:
    """The ``(from, to)`` pairs already on this machine."""
    if not have_engine():
        return set()
    packages, _translate = _engine()
    return _installed(packages)


def _legs(source: str, target: str) -> List[Tuple[str, str]]:
    """The packages needed: the direct pair, or the two legs through English."""
    if source == target:
        return []
    return [(source, target), (source, "en"), ("en", target)]


def ensure_pair(
    source: str,
    target: str,
    allow_download: bool = True,
    on_progress: Optional[Callable[[str], None]] = None,
) -> None:
    """Make sure a translation path from ``source`` to ``target`` exists.

    A direct package is used when there is one; otherwise Argos pivots through
    English, which is how the Arabic to French, Spanish and German paths work.
    """
    if source == target:
        return
    packages, translate = _engine()
    have = _installed(packages)
    if (source, target) in have:
        return
    if (source, "en") in have and ("en", target) in have:
        return
    if not allow_download:
        raise TranslateError(
            "no translation path from %s to %s is installed; run it once with "
            "the download allowed, or install the Argos packages yourself"
            % (source, target)
        )

    if on_progress:
        on_progress("looking up the Argos language packages (this list downloads once)")
    try:
        packages.update_package_index()
        available = packages.get_available_packages()
    except Exception as exc:
        raise TranslateError(
            "could not fetch the Argos package list: %s\n"
            "The language packages download once and then nothing leaves the "
            "machine. Check the connection, or install the packages with "
            "argospm and run this again." % exc
        ) from None

    wanted: List[Tuple[str, str]] = []
    if any((p.from_code, p.to_code) == (source, target) for p in available):
        wanted = [(source, target)]
    else:
        wanted = [leg for leg in ((source, "en"), ("en", target)) if leg not in have]

    for from_code, to_code in wanted:
        match = [p for p in available if p.from_code == from_code and p.to_code == to_code]
        if not match:
            raise TranslateError(
                "Argos has no package for %s to %s, directly or through English"
                % (source, target)
            )
        package = match[0]
        if on_progress:
            on_progress(
                "downloading the %s to %s package once, about %s"
                % (
                    from_code,
                    to_code,
                    "%.0f MB" % (package.package_size / 1e6)
                    if getattr(package, "package_size", None)
                    else "a hundred megabytes",
                )
            )
        try:
            packages.install_from_path(package.download())
        except Exception as exc:
            raise TranslateError(
                "could not install the %s to %s package: %s" % (from_code, to_code, exc)
            ) from None


def translate_text(text: str, source: str, target: str) -> str:
    """One piece of text, through the engine on this machine."""
    if source == target or not text.strip():
        return text
    _packages, translate = _engine()
    try:
        return translate.translate(text, source, target)
    except Exception as exc:
        raise TranslateError(
            "the engine could not translate %s to %s: %s" % (source, target, exc)
        ) from None


def translate_cues(
    cues: Sequence[Cue],
    source: str,
    target: str,
    measurer_for: Callable[[str], object],
    max_width: float,
    max_lines: int = 3,
) -> Tuple[List[Cue], List[str], int]:
    """Translate each cue, re-break it, and split it when it outgrows the frame.

    The timing of the cue as a whole does not move: a translated cue that needs
    more lines than ``max_lines`` becomes consecutive cues whose durations
    divide the original span in proportion to how much text each one carries,
    so the first still starts where the original started and the last still
    ends where the original ended. Nothing is dropped and nothing is squeezed
    into the original's line breaks.

    Returns the cues for the subtitle file, the translated text of each
    original cue (unsplit, for the Word file), and how many cues were split.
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
        out = normalize(translate_text(text, source, target))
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
