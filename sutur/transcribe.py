"""Turn speech into captions, locally, with Whisper.

The point of this module is that the timings are Whisper's. A transcription
that is re-timed to fit a preset is not a transcription any more: the caption
drifts away from the mouth on screen and the drift grows over a long clip. So
nothing here spreads a duration out. Each segment keeps the start and end
Whisper gave it, and a segment that needs more lines than the preset allows is
cut at the start of one of its own words, which is a time Whisper measured.

The engine is `faster-whisper`, which runs the same Whisper models through
CTranslate2 on the CPU, quantised to int8. It is an optional extra: nothing
else in sutur imports it, and when it is missing the error says how to install
it instead of raising an ImportError out of the middle of a caption run.

Nothing here talks to a paid service and nothing needs an account or a key. The
model is downloaded once, from the Hugging Face hub, and kept in the usual
Hugging Face cache (or in ``SUTUR_MODEL_DIR`` when that is set).
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from typing import Iterable, List, Optional, Sequence

from .subtitles import Cue

__all__ = [
    "TranscribeError",
    "Segment",
    "Word",
    "Transcript",
    "transcribe",
    "segments_to_cues",
    "MODEL_SIZES",
    "DEFAULT_MODEL",
    "INSTALL_HINT",
    "LANGUAGE_NAMES",
    "language_name",
    "have_engine",
]

#: What the models cost to download, in round numbers, so the README and the
#: CLI can say it before anyone starts a download on a metered connection.
MODEL_SIZES = {
    "tiny": "75 MB",
    "base": "145 MB",
    "small": "484 MB",
    "medium": "1.5 GB",
    "large-v3": "3.1 GB",
}

#: The model a laptop finishes a ten-minute clip with. Measured on one CPU
#: core: 9.6 s of Arabic in 1.5 s with this model, about six times faster than
#: real time, so ten minutes is under two minutes of compute.
DEFAULT_MODEL = "small"

INSTALL_HINT = 'pip install "sutur[transcribe]"'

LANGUAGE_NAMES = {
    "ar": "Arabic", "en": "English", "fr": "French", "de": "German",
    "es": "Spanish", "he": "Hebrew", "ru": "Russian", "tr": "Turkish",
    "it": "Italian", "pt": "Portuguese", "hi": "Hindi", "fa": "Persian",
    "ur": "Urdu", "zh": "Chinese", "ja": "Japanese", "el": "Greek",
    "nl": "Dutch", "pl": "Polish", "uk": "Ukrainian", "id": "Indonesian",
}


def language_name(code: str) -> str:
    """``ar`` becomes ``Arabic``; an unknown code comes back as it is."""
    code = (code or "").strip()
    name = LANGUAGE_NAMES.get(code.lower())
    return "%s (%s)" % (name, code) if name else code


class TranscribeError(RuntimeError):
    """The transcription engine is missing, or could not run."""


def have_engine() -> bool:
    """True when the optional transcription engine is installed."""
    try:
        import faster_whisper  # noqa: F401
    except Exception:  # pragma: no cover - depends on the machine
        return False
    return True


_MEMORY_WORDS = ("out of memory", "insufficient memory", "bad_alloc", "cannot allocate",
                 "not enough memory", "memory allocation", "std::bad_alloc", "killed")

SMALLER_MODEL = {"medium": "small", "large-v3": "small", "large": "small", "base": "tiny"}


def _looks_like_memory_failure(exc: Exception) -> bool:
    text = str(exc).lower()
    return any(word in text for word in _MEMORY_WORDS)


def _memory_message(model: str) -> str:
    """What to say when the model will not fit in this machine's memory."""
    smaller = SMALLER_MODEL.get(model, "base")
    return (
        "the %s model needs more memory than this computer has, so it could not "
        "be loaded. Try the smaller %s model (about %s): sutur transcribe FILE "
        "-o OUT.srt --model %s"
        % (model, smaller, MODEL_SIZES.get(smaller, "a smaller download"), smaller)
    )


def _load_engine(model: str):
    try:
        from faster_whisper import WhisperModel
    except Exception as exc:  # pragma: no cover - depends on the machine
        raise TranscribeError(
            "transcription needs the optional engine, which is not installed: "
            "%s. It is the only extra sutur has, it runs Whisper locally on the "
            "CPU, and nothing else in sutur needs it." % INSTALL_HINT
        ) from exc
    directory = os.environ.get("SUTUR_MODEL_DIR") or None
    try:
        return WhisperModel(
            model,
            device="cpu",
            compute_type="int8",
            download_root=directory,
        )
    except Exception as exc:
        if _looks_like_memory_failure(exc):
            raise TranscribeError(_memory_message(model)) from exc
        raise TranscribeError(
            "could not load the Whisper model %r: %s. The first run downloads "
            "it (%s for %s) and keeps it in the Hugging Face cache; pass "
            "--model tiny for a smaller one." % (model, exc, MODEL_SIZES.get(model, "?"), model)
        ) from exc


@dataclass
class Word:
    """One word Whisper timed."""

    start: float
    end: float
    text: str


@dataclass
class Segment:
    """One stretch of speech Whisper timed, with the words inside it."""

    start: float
    end: float
    text: str
    words: List[Word] = field(default_factory=list)


@dataclass
class Transcript:
    """What the engine heard, before any caption work."""

    segments: List[Segment] = field(default_factory=list)
    language: Optional[str] = None
    language_probability: float = 0.0
    duration: float = 0.0
    model: str = DEFAULT_MODEL

    def text(self) -> str:
        return " ".join(segment.text.strip() for segment in self.segments).strip()


FALLBACK_MODEL = "medium"


def _has_audio_signal(path: str) -> bool:
    """Is there sound in the file at all?

    A model that returns nothing on a silent file is right; one that returns
    nothing on a loud file has failed. This asks ffmpeg for the mean volume, so
    the difference can be told without guessing.
    """
    import subprocess

    try:
        completed = subprocess.run(
            ["ffmpeg", "-hide_banner", "-i", path, "-af", "volumedetect", "-f", "null", "-"],
            capture_output=True,
            text=True,
        )
    except Exception:
        return True  # cannot tell, so do not claim the file is silent
    for line in completed.stderr.splitlines():
        if "mean_volume:" in line:
            try:
                level = float(line.split("mean_volume:")[1].split("dB")[0].strip())
            except ValueError:
                return True
            return level > -50.0
    return True


def _candidate_languages(engine, path) -> List[str]:
    """The languages worth trying when detection itself is unsure.

    Whisper's own detection comes first; when it is not confident, the next two
    guesses are tried too, and the attempt that produces the most text wins.
    This only ever runs on a file that has already produced nothing.
    """
    try:
        from faster_whisper.audio import decode_audio

        audio = decode_audio(path, sampling_rate=16000)
        detected, probability, ranked = engine.detect_language(audio)
    except Exception:
        return []
    if probability >= 0.5:
        return [detected]
    return [code for code, _score in ranked[:3]] or [detected]


def _collect(engine, path, language, beam_size, vad_filter, on_progress, word_timestamps=True, model=""):
    """Run one engine over the file and collect its segments."""
    try:
        segments, info = engine.transcribe(
            path,
            language=language or None,
            beam_size=beam_size,
            word_timestamps=word_timestamps,
            vad_filter=vad_filter,
        )
    except Exception as exc:  # pragma: no cover - depends on the machine
        if _looks_like_memory_failure(exc):
            raise TranscribeError(_memory_message(model)) from exc
        raise TranscribeError("transcription failed: %s" % exc) from exc

    collected: List[Segment] = []
    for segment in segments:
        words = [
            Word(start=float(word.start), end=float(word.end), text=word.word)
            for word in (segment.words or [])
        ]
        collected.append(
            Segment(
                start=float(segment.start),
                end=float(segment.end),
                text=segment.text.strip(),
                words=words,
            )
        )
        if on_progress is not None:
            on_progress(segment)
    return collected, info


def transcribe(
    path: str,
    model: str = DEFAULT_MODEL,
    language: Optional[str] = None,
    beam_size: int = 1,
    on_progress=None,
    allow_fallback: bool = True,
) -> Transcript:
    """Transcribe an audio or video file on this machine.

    ``language=None`` lets Whisper detect it, which is the default. Passing a
    language code (``ar``, ``en``, ``fr``) skips the detection step and is
    faster and steadier on a short clip.

    ffmpeg does the decoding, so any container ffmpeg reads works: mp4, mov,
    mkv, wav, mp3.

    If the default model finds nothing at all in a file that clearly has sound
    in it, the next model up is downloaded once and the file retried, because a
    person holding a real recording should not be left with an empty subtitle
    file and a flag to discover. ``allow_fallback=False`` turns that off.
    """
    if not os.path.exists(path):
        raise TranscribeError("no such file: %s" % path)
    used = model
    engine = _load_engine(model)
    collected, info = _collect(
        engine, path, language, beam_size, True, on_progress, model=model
    )

    if (
        not collected
        and allow_fallback
        and model == DEFAULT_MODEL
        and _has_audio_signal(path)
    ):
        if on_progress is not None:
            on_progress(
                "the %s model found no speech in %s, though the file has sound. "
                "Downloading the %s model once (about %s) and trying again"
                % (model, os.path.basename(path), FALLBACK_MODEL,
                   MODEL_SIZES.get(FALLBACK_MODEL, "a gigabyte"))
            )
        used = FALLBACK_MODEL
        engine = _load_engine(FALLBACK_MODEL)
        # word timestamps are the strictest setting and the one that returns
        # nothing on hard audio, so the retry does without them
        candidates = [language] if language else _candidate_languages(engine, path)
        best: List[Segment] = []
        best_info = info
        for candidate in candidates or [None]:
            collected, info = _collect(
                engine, path, candidate, beam_size, False, on_progress,
                word_timestamps=False, model=used,
            )
            if sum(len(segment.text) for segment in collected) > sum(
                len(segment.text) for segment in best
            ):
                best, best_info = collected, info
            if best:
                break
        collected, info = best, best_info

    return Transcript(
        segments=collected,
        language=getattr(info, "language", None),
        language_probability=float(getattr(info, "language_probability", 0.0) or 0.0),
        duration=float(getattr(info, "duration", 0.0) or 0.0),
        model=used,
    )


def _word_times(segment: Segment, tokens: Sequence[str]) -> List[Optional[float]]:
    """The start time of each of ``tokens``, matched against Whisper's words.

    The tokens are the words of the wrapped lines, in order, so the i-th token
    is the i-th word Whisper timed. Where the two disagree - Whisper sometimes
    splits a hyphenated word, and punctuation is attached differently - the
    match falls back to None rather than to a guessed time.
    """
    if not segment.words or len(segment.words) != len(tokens):
        return [None] * len(tokens)
    return [word.start for word in segment.words]


def segments_to_cues(
    transcript: Transcript,
    measurer_for,
    max_width: float,
    max_lines: int = 3,
) -> List[Cue]:
    """Wrap each segment, keeping Whisper's timings.

    ``measurer_for`` is called with each segment's text and returns the
    measurer for it, exactly as the rest of sutur does, so a transcribed clip
    in Arabic, English and French gets the right face per caption.

    A segment that fits in ``max_lines`` becomes one cue with the segment's own
    start and end. A segment that needs more is cut into consecutive cues at
    the start of a word Whisper timed; when there are no word times to cut on,
    the segment stays one cue rather than being given invented timings.
    """
    from .breaks import normalize, tokenize, wrap_report

    cues: List[Cue] = []
    for segment in transcript.segments:
        text = normalize(segment.text)
        if not text:
            continue
        measurer = measurer_for(text)
        lines = wrap_report(text, measurer, max_width).lines
        if not lines:
            continue
        if len(lines) <= max_lines:
            cues.append(Cue(segment.start, segment.end, lines))
            continue

        tokens = tokenize(text, glue_latin=None)
        times = _word_times(segment, tokens)
        chunks: List[List[str]] = []
        for start in range(0, len(lines), max_lines):
            chunks.append(lines[start:start + max_lines])
        if times and len(chunks) > 1:
            # the start of the first word of every chunk after the first, which
            # is a time Whisper measured rather than one we worked out
            cuts: List[float] = []
            consumed = 0
            usable = True
            for chunk in chunks[:-1]:
                consumed += sum(len(line.split(" ")) for line in chunk)
                if consumed >= len(times):
                    usable = False
                    break
                cuts.append(times[consumed])
            if usable and len(cuts) == len(chunks) - 1:
                clock = segment.start
                for index, chunk in enumerate(chunks):
                    end = cuts[index] if index < len(cuts) else segment.end
                    cues.append(Cue(clock, max(end, clock + 0.2), chunk))
                    clock = end
                continue
        # no usable word times: one cue, all the lines, the real duration
        cues.append(Cue(segment.start, segment.end, lines))
    return cues


def write_srt(cues: Iterable[Cue], path: str) -> str:
    """Write cues as an SRT file, with their lines as they were wrapped."""
    blocks = []
    for index, cue in enumerate(cues, 1):
        body = "\n".join(cue.lines)
        blocks.append("%d\n%s --> %s\n%s\n" % (index, _srt_time(cue.start), _srt_time(cue.end), body))
    with open(path, "w", encoding="utf-8", newline="\n") as handle:
        handle.write("\n".join(blocks))
    return path


def _srt_time(seconds: float) -> str:
    """``HH:MM:SS,mmm``, the millisecond form SRT players expect."""
    millis = int(round(max(0.0, seconds) * 1000))
    hours, rest = divmod(millis, 3600000)
    minutes, rest = divmod(rest, 60000)
    secs, ms = divmod(rest, 1000)
    return "%02d:%02d:%02d,%03d" % (hours, minutes, secs, ms)
