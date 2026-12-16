"""Transcription: real timings kept, lines re-broken by the caption engine.

The engine is stubbed here, so these run without faster-whisper installed.
One end-to-end test uses a real engine and a real clip when
``SUTUR_ASR_AUDIO`` names one; it skips otherwise.
"""

import os
import tempfile
import unittest
import zipfile
from unittest import mock

from sutur import transcribe as asr
from sutur.subtitles import parse_srt

WORDS = [
    ("في", 0.0, 0.4),
    ("الشهر", 0.4, 0.9),
    ("الأول", 0.9, 1.3),
    ("من", 1.3, 1.5),
    ("الحرب", 1.5, 2.0),
    ("فقد", 2.0, 2.4),
    ("الاقتصاد", 2.4, 3.0),
    ("المصري", 3.0, 3.5),
]


class FakeWord:
    def __init__(self, word, start, end):
        self.word = word
        self.start = start
        self.end = end


class FakeSegment:
    def __init__(self, text, start, end, words=None):
        self.text = text
        self.start = start
        self.end = end
        self.words = words


class FakeInfo:
    language = "ar"
    language_probability = 0.98
    duration = 3.5


class FakeEngine:
    def __init__(self, segments, info=None):
        self._segments = segments
        self._info = info or FakeInfo()

    def transcribe(self, path, **kwargs):
        self.called_with = kwargs
        return iter(self._segments), self._info


class FakeMeasurer:
    """Ten units per character, whatever the face."""

    def width(self, text):
        return len(text) * 10


def measurer(_text):
    return FakeMeasurer()


def _temp_clip(folder):
    path = os.path.join(folder, "clip.mp4")
    with open(path, "wb") as handle:
        handle.write(b"\x00")
    return path


class TranscribeTests(unittest.TestCase):
    def setUp(self):
        self._folder = tempfile.TemporaryDirectory()
        self.clip = _temp_clip(self._folder.name)

    def tearDown(self):
        self._folder.cleanup()

    def test_segments_keep_the_engine_timings(self):
        engine = FakeEngine(
            [
                FakeSegment(
                    "في الشهر الأول من الحرب",
                    0.0,
                    2.0,
                    [FakeWord(w, s, e) for w, s, e in WORDS[:5]],
                )
            ]
        )
        with mock.patch.object(asr, "_load_engine", return_value=engine):
            transcript = asr.transcribe(self.clip, model="base")
        self.assertEqual(transcript.language, "ar")
        self.assertAlmostEqual(transcript.language_probability, 0.98)
        cues = asr.segments_to_cues(transcript, measurer, 600, 2)
        self.assertTrue(cues)
        self.assertAlmostEqual(cues[0].start, 0.0)
        self.assertAlmostEqual(cues[-1].end, 2.0)
        # every cue starts and ends on a time the engine measured
        allowed = {0.0, 2.0} | {s for _, s, _ in WORDS[:5]} | {e for _, _, e in WORDS[:5]}
        for cue in cues:
            self.assertIn(round(cue.start, 3), {round(a, 3) for a in allowed})
            self.assertIn(round(cue.end, 3), {round(a, 3) for a in allowed})

    def test_a_long_segment_is_split_only_at_measured_word_starts(self):
        text = " ".join(w for w, _, _ in WORDS)
        engine = FakeEngine(
            [FakeSegment(text, 0.0, 3.5, [FakeWord(w, s, e) for w, s, e in WORDS])]
        )
        with mock.patch.object(asr, "_load_engine", return_value=engine):
            transcript = asr.transcribe(self.clip)
        cues = asr.segments_to_cues(transcript, measurer, 150, 1)
        self.assertGreater(len(cues), 1)
        starts = {s for _, s, _ in WORDS} | {0.0}
        ends = {e for _, _, e in WORDS} | {3.5}
        for cue in cues:
            self.assertIn(round(cue.start, 3), {round(x, 3) for x in starts})
            self.assertIn(round(cue.end, 3), {round(x, 3) for x in ends})
        # cues run forward without overlapping
        for earlier, later in zip(cues, cues[1:]):
            self.assertAlmostEqual(earlier.end, later.start)

    def test_word_times_of_the_wrong_length_are_not_used(self):
        # one word object for eight words: nothing lines up, so the segment
        # stays one cue rather than getting invented times
        engine = FakeEngine(
            [
                FakeSegment(
                    " ".join(w for w, _, _ in WORDS),
                    0.0,
                    3.5,
                    [FakeWord("في", 0.0, 0.4)],
                )
            ]
        )
        with mock.patch.object(asr, "_load_engine", return_value=engine):
            transcript = asr.transcribe(self.clip)
        cues = asr.segments_to_cues(transcript, measurer, 300, 2)
        self.assertEqual(len(cues), 1)
        self.assertAlmostEqual(cues[0].start, 0.0)
        self.assertAlmostEqual(cues[0].end, 3.5)

    def test_language_is_passed_through_and_the_default_model_is_small(self):
        engine = FakeEngine([])
        with mock.patch.object(asr, "_load_engine", return_value=engine):
            asr.transcribe(self.clip, language="ar", beam_size=1)
        self.assertEqual(engine.called_with["language"], "ar")
        self.assertEqual(engine.called_with["beam_size"], 1)
        self.assertIn(asr.DEFAULT_MODEL, asr.MODEL_SIZES)
        # small is the default because base is unusable on real Arabic audio
        self.assertEqual(asr.DEFAULT_MODEL, "small")
        self.assertEqual(asr.FALLBACK_MODEL, "medium")

    def test_a_missing_engine_names_the_install_command(self):
        with mock.patch.dict("sys.modules", {"faster_whisper": None}):
            with self.assertRaises(asr.TranscribeError) as caught:
                asr._load_engine("base")
        message = str(caught.exception)
        self.assertIn(asr.INSTALL_HINT, message)
        self.assertNotIn("Traceback", message)

    def test_empty_engine_output_gives_no_cues(self):
        engine = FakeEngine([])
        with mock.patch.object(asr, "_load_engine", return_value=engine):
            transcript = asr.transcribe(self.clip)
        self.assertEqual(asr.segments_to_cues(transcript, measurer, 600, 2), [])


class WriteTests(unittest.TestCase):
    def setUp(self):
        self._folder = tempfile.TemporaryDirectory()
        self.clip = _temp_clip(self._folder.name)
        engine = FakeEngine(
            [FakeSegment("في الشهر الأول من الحرب فقد الاقتصاد المصري", 0.0, 3.5,
                         [FakeWord(w, s, e) for w, s, e in WORDS])]
        )
        with mock.patch.object(asr, "_load_engine", return_value=engine):
            self.transcript = asr.transcribe(self.clip)
        self.cues = asr.segments_to_cues(self.transcript, measurer, 300, 2)
        self.dir = self._folder.name

    def tearDown(self):
        self._folder.cleanup()

    def test_srt_uses_milliseconds_and_parses_back(self):
        path = os.path.join(self.dir, "out.srt")
        asr.write_srt(self.cues, path)
        with open(path, encoding="utf-8") as handle:
            text = handle.read()
        self.assertRegex(text, r"\d\d:\d\d:\d\d,\d\d\d --> \d\d:\d\d:\d\d,\d\d\d")
        back = parse_srt(text)
        self.assertEqual(len(back), len(self.cues))
        for original, parsed in zip(self.cues, back):
            self.assertAlmostEqual(original.start, parsed.start, places=3)
            self.assertAlmostEqual(original.end, parsed.end, places=3)
            self.assertEqual(original.text, parsed.text)

    def test_docx_is_a_heading_and_a_table_of_cues(self):
        from sutur.docx import write_docx

        path = os.path.join(self.dir, "out.docx")
        write_docx(
            self.cues,
            path,
            title="interview.mp4",
            language="Arabic (ar)",
            date="16 December 2026",
            right_to_left=True,
        )
        with zipfile.ZipFile(path) as archive:
            names = set(archive.namelist())
            document = archive.read("word/document.xml").decode("utf-8")
        self.assertIn("[Content_Types].xml", names)
        self.assertIn("word/document.xml", names)
        # a heading with the file, the language and the date
        self.assertIn("interview.mp4", document)
        self.assertIn("Arabic (ar)", document)
        self.assertIn("16 December 2026", document)
        # one table, a header row and one row per cue
        self.assertEqual(document.count("<w:tbl>"), 1)
        self.assertEqual(document.count("<w:tr>"), len(self.cues) + 1)
        self.assertIn("Timecode", document)
        self.assertIn("00:00:00.00 - 00:00:03.50", document)
        self.assertIn('<w:rtl w:val="0"/>', document)
        # two columns, the text in the second
        self.assertIn('<w:gridCol w:w="3700"/>', document)
        self.assertIn("<w:bidi/>", document)
        for cue in self.cues:
            self.assertIn(cue.lines[0], document)
        # the filename is not a line of body text before the table
        self.assertLess(document.index("interview.mp4"), document.index("<w:tbl>"))

    def test_docx_carries_a_translation_in_a_third_column(self):
        from sutur.docx import write_docx

        path = os.path.join(self.dir, "both.docx")
        translated = [["In the first month of the war"] for _ in self.cues]
        write_docx(
            self.cues,
            path,
            title="interview.mp4",
            language="Arabic (ar)",
            target_language="English (en)",
            translations=translated,
            date="16 December 2026",
        )
        with zipfile.ZipFile(path) as archive:
            document = archive.read("word/document.xml").decode("utf-8")
        self.assertEqual(document.count('<w:gridCol w:w="3150"/>'), 2)
        self.assertEqual(document.count("<w:tc>"), 3 * (len(self.cues) + 1))
        self.assertIn("English (en)", document)
        self.assertIn("In the first month of the war", document)

    def test_one_translation_per_cue_is_enforced(self):
        from sutur.docx import write_docx

        with self.assertRaises(ValueError):
            write_docx(self.cues, os.path.join(self.dir, "bad.docx"), translations=[])

    def test_the_same_transcript_writes_the_same_bytes(self):
        from sutur.docx import write_docx

        first = os.path.join(self.dir, "a.docx")
        second = os.path.join(self.dir, "b.docx")
        for path in (first, second):
            write_docx(self.cues, path, title="clip.mp4", date="16 December 2026")
        with open(first, "rb") as one, open(second, "rb") as two:
            self.assertEqual(one.read(), two.read())


class CliTests(unittest.TestCase):
    def test_missing_engine_exits_with_the_install_command(self):
        from sutur import cli

        with tempfile.TemporaryDirectory() as folder:
            clip = os.path.join(folder, "clip.mp4")
            with open(clip, "wb") as handle:
                handle.write(b"\x00")
            out = os.path.join(folder, "out.srt")
            with mock.patch.object(
                cli, "transcribe", side_effect=asr.TranscribeError(asr.INSTALL_HINT)
            ):
                with mock.patch("sys.stderr") as stderr:
                    code = cli.main(["transcribe", clip, "-o", out])
                    written = "".join(call.args[0] for call in stderr.write.call_args_list)
        self.assertEqual(code, 5)
        self.assertIn("pip install", written)

    def test_a_real_clip_transcribes_end_to_end(self):
        clip = os.environ.get("SUTUR_ASR_AUDIO")
        if not clip or not os.path.exists(clip) or not asr.have_engine():
            self.skipTest("set SUTUR_ASR_AUDIO to a clip and install the extra to run this")
        from sutur import cli

        with tempfile.TemporaryDirectory() as folder:
            out = os.path.join(folder, "out.srt")
            code = cli.main(["transcribe", clip, "-o", out, "--model", "tiny"])
            self.assertEqual(code, 0)
            with open(out, encoding="utf-8") as handle:
                cues = parse_srt(handle.read())
        self.assertTrue(cues)
        self.assertTrue(all(cue.end > cue.start for cue in cues))


class FallbackTests(unittest.TestCase):
    """A real recording must not leave someone with an empty subtitle file."""

    def setUp(self):
        self._folder = tempfile.TemporaryDirectory()
        self.clip = _temp_clip(self._folder.name)

    def tearDown(self):
        self._folder.cleanup()

    def _segment(self):
        return FakeSegment("نص", 0.0, 1.0, [FakeWord("نص", 0.0, 1.0)])

    def test_an_empty_result_on_loud_audio_falls_back_to_the_larger_model(self):
        asked = []

        def load(model):
            asked.append(model)
            if model == asr.DEFAULT_MODEL:
                return FakeEngine([])
            return FakeEngine([self._segment()])

        messages = []
        with mock.patch.object(asr, "_load_engine", side_effect=load), \
             mock.patch.object(asr, "_has_audio_signal", return_value=True):
            transcript = asr.transcribe(self.clip, on_progress=messages.append)
        self.assertEqual(asked, [asr.DEFAULT_MODEL, asr.FALLBACK_MODEL])
        self.assertEqual(transcript.model, asr.FALLBACK_MODEL)
        self.assertEqual(len(transcript.segments), 1)
        self.assertTrue(any("no speech" in message for message in messages))
        notes = [message for message in messages if isinstance(message, str)]
        self.assertTrue(any("no speech" in note for note in notes))
        # the download is named before it happens, with its size
        self.assertTrue(any(asr.MODEL_SIZES[asr.FALLBACK_MODEL] in note for note in notes))

    def test_a_real_result_does_not_fall_back(self):
        asked = []

        def load(model):
            asked.append(model)
            return FakeEngine([self._segment()])

        with mock.patch.object(asr, "_load_engine", side_effect=load), \
             mock.patch.object(asr, "_has_audio_signal", return_value=True):
            transcript = asr.transcribe(self.clip)
        self.assertEqual(asked, [asr.DEFAULT_MODEL])
        self.assertEqual(transcript.model, asr.DEFAULT_MODEL)

    def test_a_silent_file_does_not_fall_back(self):
        asked = []

        def load(model):
            asked.append(model)
            return FakeEngine([])

        with mock.patch.object(asr, "_load_engine", side_effect=load), \
             mock.patch.object(asr, "_has_audio_signal", return_value=False):
            transcript = asr.transcribe(self.clip)
        self.assertEqual(asked, [asr.DEFAULT_MODEL])
        self.assertEqual(transcript.segments, [])

    def test_the_fallback_can_be_turned_off(self):
        asked = []

        def load(model):
            asked.append(model)
            return FakeEngine([])

        with mock.patch.object(asr, "_load_engine", side_effect=load), \
             mock.patch.object(asr, "_has_audio_signal", return_value=True):
            asr.transcribe(self.clip, allow_fallback=False)
        self.assertEqual(asked, [asr.DEFAULT_MODEL])


class MemoryTests(unittest.TestCase):
    def test_a_model_that_cannot_fit_says_so_and_names_the_smaller_one(self):
        with tempfile.TemporaryDirectory() as folder:
            clip = _temp_clip(folder)
            with mock.patch.object(asr, "_load_engine", side_effect=asr.TranscribeError(
                asr._memory_message("medium")
            )):
                with self.assertRaises(asr.TranscribeError) as caught:
                    asr.transcribe(clip)
        message = str(caught.exception)
        self.assertIn("more memory than this computer has", message)
        self.assertIn("--model small", message)
        self.assertNotIn("Traceback", message)

    def test_a_memory_failure_is_recognised_and_a_plain_error_is_not(self):
        self.assertTrue(asr._looks_like_memory_failure(RuntimeError("out of memory")))
        self.assertTrue(asr._looks_like_memory_failure(RuntimeError("std::bad_alloc")))
        self.assertFalse(asr._looks_like_memory_failure(RuntimeError("no such file")))

    def test_the_engine_load_turns_a_memory_error_into_that_message(self):
        class Boom(Exception):
            pass

        # a stand-in for the engine, so this runs on a machine without the
        # transcribe extra: the failure being tested is ours, not theirs
        fake_engine = mock.Mock()
        fake_engine.WhisperModel.side_effect = Boom("insufficient memory")
        with mock.patch.dict("sys.modules", {"faster_whisper": fake_engine}):
            with self.assertRaises(asr.TranscribeError) as caught:
                asr._load_engine("large-v3")
        self.assertIn("more memory than this computer has", str(caught.exception))


if __name__ == "__main__":
    unittest.main()
