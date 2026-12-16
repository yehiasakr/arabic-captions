"""Read subtitles, time them, and hand the ASS writer blocks that fit.

Three inputs, one output:

* an SRT or VTT file - timings are kept, the text is re-broken
* plain text - sentences become cues, spread across the video's duration in
  proportion to how much text each one carries
* cues that are too long for the frame - split into consecutive cues so a
  caption never shows four lines on a three-line preset
"""

from __future__ import annotations

import html
import re
from dataclasses import dataclass, field
from typing import List, Optional, Sequence, Tuple

from .breaks import normalize, text_direction, tokenize, wrap_report
from .widths import Measurer, MeasurerChooser

__all__ = [
    "Cue",
    "CaptionEvent",
    "SubtitleError",
    "parse_srt",
    "parse_vtt",
    "parse_subtitles",
    "text_to_cues",
    "build_events",
    "build_scripted_events",
    "parse_timecode",
]

_TIME_RE = re.compile(
    r"(?P<h>\d+):(?P<m>\d{1,2}):(?P<s>\d{1,2})(?:[,.](?P<ms>\d{1,3}))?"
)
_TIME_SHORT_RE = re.compile(r"(?P<m>\d{1,2}):(?P<s>\d{1,2})(?:[,.](?P<ms>\d{1,3}))?")
_ARROW_RE = re.compile(r"-->")
_SENTENCE_END_RE = re.compile(r"(?<=[.!?؟…])\s+")


@dataclass
class Cue:
    """One timed caption."""

    start: float
    end: float
    lines: List[str] = field(default_factory=list)

    @property
    def text(self) -> str:
        return " ".join(self.lines)

    @property
    def duration(self) -> float:
        return max(0.0, self.end - self.start)

    def shifted(self, offset: float) -> "Cue":
        return Cue(self.start + offset, self.end + offset, list(self.lines))


def parse_timecode(value: str) -> float:
    """Parse ``00:00:01,500``, ``00:00:01.500`` or ``01:02.500`` into seconds.

    Minutes and seconds are clock fields, so they stop at 59: a file that says
    ``00:99:00,000`` means something sutur cannot know, and guessing at it
    would put the caption at the wrong time. Hours are not a clock field in
    the same way - ``100:00:00,000`` is a long video, not a typo - so they are
    left open.
    """
    text = value.strip()
    match = _TIME_RE.fullmatch(text)
    if match:
        hours = int(match.group("h"))
        minutes = int(match.group("m"))
        seconds = int(match.group("s"))
    else:
        match = _TIME_SHORT_RE.fullmatch(text)
        if not match:
            raise ValueError("not a timecode: %r" % value)
        hours = 0
        minutes = int(match.group("m"))
        seconds = int(match.group("s"))
    if minutes > 59:
        raise ValueError("minutes out of range 0-59: %r" % value)
    if seconds > 59:
        raise ValueError("seconds out of range 0-59: %r" % value)
    fraction = match.group("ms") or "0"
    millis = int(fraction.ljust(3, "0")[:3])
    return hours * 3600 + minutes * 60 + seconds + millis / 1000.0


_MARKUP_RE = re.compile(r"<[^>]{1,40}>")
_OVERRIDE_RE = re.compile(r"\{[^}]{0,80}\}")


def _clean_lines(lines: Sequence[str]) -> List[str]:
    """Normalise cue text and drop the inline markup SRT/VTT files often carry.

    ``<i>``, ``<b>``, ``{\an8}`` and friends are styling hints for other
    players. sutur applies one style to every caption, so they are removed
    rather than printed as literal characters.
    """
    out = []
    for line in lines:
        text = html.unescape(line)
        text = _MARKUP_RE.sub("", text)
        text = _OVERRIDE_RE.sub("", text)
        text = text.replace("{", "").replace("}", "")
        text = normalize(text)
        if text:
            out.append(text)
    return out


@dataclass
class CaptionEvent:
    """One timed caption as it will be written out.

    ``direction`` is the direction of the *cue* this event came from, not of
    the line: a caption reads one way however its text was wrapped, so every
    line of an Arabic cue carries the Arabic cue's direction even when that
    line happens to be a Latin name. ``measurer`` is the one that measured the
    lines, so the face and the width come from the same font.
    """

    start: float
    end: float
    lines: List[str]
    direction: str = "ltr"
    measurer: Optional[Measurer] = None

    @property
    def text(self) -> str:
        return " ".join(self.lines)

    def ass_lines(self) -> List[str]:
        """The lines as ASS text fields, with this cue's direction and face."""
        if self.measurer is None:  # pragma: no cover - defensive
            return list(self.lines)
        return [
            self.measurer.ass_text(line, direction=self.direction)
            for line in self.lines
        ]


class SubtitleError(ValueError):
    """A subtitle file sutur cannot read without losing a caption.

    Raised instead of dropping a cue. A caption tool that silently leaves a
    line out of the video is worse than one that stops and says which line it
    could not read, because the loss is invisible until someone watches the
    result.
    """


_CUE_INDEX_RE = re.compile(r"^\d+$")

#: Blocks a WebVTT file may carry that are not cues.
_VTT_METADATA = ("NOTE", "STYLE", "REGION", "X-TIMESTAMP-MAP")


def _cue_label(lines: Sequence[str], ordinal: int) -> str:
    """The cue's own index when the file gives one, else its position."""
    first = lines[0].strip()
    if _CUE_INDEX_RE.match(first):
        return first
    return str(ordinal)


def _read_timecode(raw: str, source: str, label: str, line: str) -> float:
    """``raw`` as seconds, or a :class:`SubtitleError` naming the cue."""
    try:
        return parse_timecode(raw)
    except ValueError as exc:
        raise SubtitleError(
            "%s cue %s: %s; the line reads %r"
            % (source, label, exc, line.strip())
        ) from None


def _parse_cues(content: str, source: str, vtt: bool) -> List[Cue]:
    """Shared SRT/VTT reader. Never drops a block that carries text."""
    text = content.replace("\ufeff", "").replace("\r\n", "\n").replace("\r", "\n")
    cues: List[Cue] = []
    for block in re.split(r"\n\s*\n", text):
        lines = [line for line in block.split("\n") if line.strip()]
        if not lines:
            continue
        if vtt:
            head = lines[0].strip().upper()
            if head.startswith("WEBVTT") or head.startswith(_VTT_METADATA):
                continue
        timing_index = None
        for index, line in enumerate(lines[:3]):
            if _ARROW_RE.search(line):
                timing_index = index
                break
        label = _cue_label(lines, len(cues) + 1)
        if timing_index is None:
            if len(lines) == 1 and _CUE_INDEX_RE.match(lines[0].strip()):
                # A stray cue number with no text under it loses nothing.
                continue
            raise SubtitleError(
                "%s cue %s has no timestamp line (a --> b): %r"
                % (source, label, lines[0].strip())
            )
        timing = lines[timing_index]
        start_raw, _, rest = timing.partition("-->")
        start_raw = start_raw.strip()
        end_raw = rest.strip().split(" ")[0] if rest.strip() else ""
        start = _read_timecode(start_raw, source, label, timing)
        end = _read_timecode(end_raw, source, label, timing)
        if end < start:
            raise SubtitleError(
                "%s cue %s ends at %r, before it starts at %r"
                % (source, label, end_raw, start_raw)
            )
        cues.append(Cue(start, end, _clean_lines(lines[timing_index + 1:])))
    return cues


def parse_srt(content: str) -> List[Cue]:
    """Parse an SRT file into cues.

    Raises :class:`SubtitleError` for a cue whose timestamp cannot be read,
    whose fields are out of range, or whose end comes before its start.
    """
    return _parse_cues(content, "SRT", vtt=False)


def parse_vtt(content: str) -> List[Cue]:
    """Parse a WebVTT file into cues. Same strictness as :func:`parse_srt`."""
    return _parse_cues(content, "VTT", vtt=True)


def parse_subtitles(content: str) -> List[Cue]:
    """Parse SRT or VTT, guessing from the content."""
    stripped = content.lstrip("\ufeff \t\n")
    if stripped.upper().startswith("WEBVTT"):
        return parse_vtt(content)
    for line in content.splitlines():
        if "-->" not in line:
            continue
        # The separator before the arrow decides it: SRT writes a comma,
        # VTT a period. Reading it off the arrow line also works when the
        # timestamp itself is malformed, so the error names the right format.
        head = line.split("-->")[0]
        if "," in head:
            return parse_srt(content)
        if "." in head:
            return parse_vtt(content)
    raise ValueError("this does not look like an SRT or VTT file")


def _sentences(text: str) -> List[str]:
    parts: List[str] = []
    for paragraph in normalize(text).split("\n"):
        if not paragraph:
            continue
        for piece in _SENTENCE_END_RE.split(paragraph):
            piece = piece.strip()
            if piece:
                parts.append(piece)
    return parts


def _split_on_commas(sentence: str) -> List[str]:
    pieces = [p.strip() for p in re.split(r"(?<=[،,])\s+", sentence) if p.strip()]
    return pieces or [sentence]


def _split_sentence(
    sentence: str,
    line_count: int,
    measurer: Measurer,
    max_width: float,
    max_lines: int,
) -> List[str]:
    """Cut one over-long sentence into evenly weighted, comma-aware parts."""
    groups = max(2, -(-line_count // max_lines))
    pieces = _split_on_commas(sentence)
    if len(pieces) < groups:
        pieces = tokenize(sentence)
    widths = [measurer.width(piece) + measurer.width(" ") for piece in pieces]
    parts = [" ".join(bucket) for bucket in _group_tokens(pieces, widths, groups)]
    parts = [part for part in parts if part]
    if len(parts) == 1:
        lines = wrap_report(sentence, measurer, max_width).lines
        step = max_lines
        parts = [" ".join(lines[i:i + step]) for i in range(0, len(lines), step)]
    return parts


def _merge_short_blocks(
    blocks: List[str], measurer: Measurer, max_width: float, max_lines: int
) -> List[str]:
    """Fold a scrap of text into its neighbour rather than giving it its own cue."""
    if len(blocks) < 2:
        return blocks
    average = sum(len(block) for block in blocks) / len(blocks)
    floor = 0.45 * average
    merged: List[str] = []
    for block in blocks:
        if merged and len(block) < floor:
            candidate = merged[-1] + " " + block
            if len(wrap_report(candidate, measurer, max_width).lines) <= max_lines:
                merged[-1] = candidate
                continue
        merged.append(block)
    if len(merged) > 1 and len(merged[0]) < floor:
        candidate = merged[0] + " " + merged[1]
        if len(wrap_report(candidate, measurer, max_width).lines) <= max_lines:
            merged[0] = candidate
            del merged[1]
    return merged


def _allocate(
    weights: Sequence[float], duration: float, min_duration: float
) -> List[float]:
    """Split ``duration`` by weight, keeping every cue at or above the minimum."""
    total = float(sum(weights)) or 1.0
    spans = [duration * weight / total for weight in weights]
    if min_duration > 0 and duration >= min_duration * len(spans):
        for _ in range(4):
            deficit = sum(max(0.0, min_duration - span) for span in spans)
            if deficit <= 1e-9:
                break
            spare = sum(max(0.0, span - min_duration) for span in spans)
            if spare <= 1e-9:
                break
            spans = [
                min_duration
                if span < min_duration
                else span - (span - min_duration) * deficit / spare
                for span in spans
            ]
    scale = duration / (sum(spans) or 1.0)
    return [span * scale for span in spans]


def text_to_cues(
    text: str,
    duration: float,
    measurer: Measurer,
    max_width: float,
    max_lines: int = 3,
    min_duration: float = 0.9,
) -> List[Cue]:
    """Turn plain text into cues that fit, spread across ``duration`` seconds."""
    if duration <= 0:
        raise ValueError("duration must be positive")

    # Prefer two lines per caption even when the preset allows three: a
    # caption that fills the cap every time is harder to read than one that
    # breathes. A single long sentence may still use all of max_lines.
    soft_lines = max(1, min(2, max_lines))
    blocks: List[str] = []
    pending = ""
    for sentence in _sentences(text):
        candidate = (pending + " " + sentence).strip() if pending else sentence
        limit = max_lines if not pending else soft_lines
        if len(wrap_report(candidate, measurer, max_width).lines) <= limit:
            pending = candidate
            continue
        if pending:
            blocks.append(pending)
            pending = ""
        sentence_lines = len(wrap_report(sentence, measurer, max_width).lines)
        if sentence_lines <= max_lines:
            pending = sentence
            continue
        # A single sentence too long for one caption. Split it into evenly
        # weighted parts, at commas where the sentence has any, so the last
        # caption is not a leftover scrap.
        blocks.extend(_split_sentence(sentence, sentence_lines, measurer, max_width, max_lines))
        pending = ""
    if pending:
        blocks.append(pending)
    if not blocks:
        return []

    blocks = _merge_short_blocks(blocks, measurer, max_width, max_lines)
    weights = [max(1, len(block)) for block in blocks]
    spans = _allocate(weights, duration, min_duration)

    cues: List[Cue] = []
    clock = 0.0
    for index, block in enumerate(blocks):
        end = duration if index == len(blocks) - 1 else clock + spans[index]
        cues.append(Cue(clock, end, [block]))
        clock = end
    return cues


def _group_tokens(tokens: Sequence[str], widths: Sequence[float], groups: int) -> List[List[str]]:
    """Split tokens into ``groups`` runs of roughly equal width."""
    if groups <= 1 or len(tokens) <= 1:
        return [list(tokens)]
    total = sum(widths) or 1.0
    target = total / groups
    result: List[List[str]] = []
    current: List[str] = []
    running = 0.0
    remaining_groups = groups
    for index, token in enumerate(tokens):
        current.append(token)
        running += widths[index]
        tokens_left = len(tokens) - index - 1
        if (
            remaining_groups > 1
            and running >= target * (groups - remaining_groups + 1) - 1e-6
            and tokens_left >= remaining_groups - 1
        ):
            result.append(current)
            current = []
            remaining_groups -= 1
    if current:
        result.append(current)
    while len(result) > groups:  # pragma: no cover - defensive
        tail = result.pop()
        result[-1].extend(tail)
    return result


def _events_for_cue(
    cue: Cue,
    measurer: Measurer,
    max_width: float,
    max_lines: int,
) -> List[Tuple[float, float, List[str]]]:
    """Wrap one cue with one measurer, splitting it if it needs more lines."""
    events: List[Tuple[float, float, List[str]]] = []
    text = normalize(cue.text)
    if not text:
        return events
    wrapped = wrap_report(text, measurer, max_width)
    lines = wrapped.lines
    if not lines:
        return events
    if len(lines) <= max_lines:
        events.append((cue.start, cue.end, lines))
        return events

    tokens = tokenize(text)
    widths = [measurer.width(token) for token in tokens]
    groups = -(-len(lines) // max_lines)  # ceil
    parts = _group_tokens(tokens, widths, groups)
    texts = [" ".join(part) for part in parts if part]
    if not texts:  # pragma: no cover - defensive
        texts = [" ".join(lines)]

    total_chars = float(sum(len(part) for part in texts)) or 1.0
    clock = cue.start
    for index, part in enumerate(texts):
        share = cue.duration * len(part) / total_chars
        end = cue.end if index == len(texts) - 1 else min(cue.end, clock + share)
        part_lines = wrap_report(part, measurer, max_width).lines
        if len(part_lines) > max_lines:  # pragma: no cover - defensive
            part_lines = part_lines[:max_lines]
        events.append((clock, max(end, clock + 0.2), part_lines))
        clock = end
    return events


def build_events(
    cues: Sequence[Cue],
    measurer: Measurer,
    max_width: float,
    max_lines: int = 3,
) -> List[Tuple[float, float, List[str]]]:
    """Wrap every cue and split any cue that needs more than ``max_lines``."""
    events: List[Tuple[float, float, List[str]]] = []
    for cue in cues:
        events.extend(_events_for_cue(cue, measurer, max_width, max_lines))
    return events


def build_scripted_events(
    cues: Sequence[Cue],
    chooser: MeasurerChooser,
    max_width: float,
    max_lines: int = 3,
) -> List[CaptionEvent]:
    """Wrap every cue in the face its own script asks for.

    The multi-script entry point: each cue is measured with the face chosen
    from its own characters and carries its own base direction, so one
    subtitle file can hold Arabic, Hebrew, Devanagari and Latin captions, each
    set in a face that can draw it, at one em size.
    """
    events: List[CaptionEvent] = []
    for cue in cues:
        text = normalize(cue.text)
        if not text:
            continue
        measurer = chooser.measurer_for(text)
        direction = text_direction(text)
        for start, end, lines in _events_for_cue(cue, measurer, max_width, max_lines):
            events.append(
                CaptionEvent(start, end, lines, direction=direction, measurer=measurer)
            )
    return events
