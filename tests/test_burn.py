"""A burn that fails or is interrupted leaves no video at the destination.

0.1.6 handed ffmpeg the destination path, so a Ctrl-C at 40% left a truncated
file with the finished name: it plays as far as it got and looks like a
complete export that lost its tail. ffmpeg now writes a temporary file beside
the destination and the file is renamed into place only on success.
"""

import os
import signal
import subprocess
import sys
import tempfile
import textwrap
import time
import unittest
from unittest import mock

from satar.burn import FfmpegError, burn

from .helpers import have_ffmpeg

FAKE_FFPROBE = """#!/bin/sh
printf '%s' '{"streams":[{"width":320,"height":240,"duration":"1.0"}],"format":{"duration":"1.0"}}'
"""

FAKE_FFMPEG = textwrap.dedent(
    '''\
    #!/usr/bin/env python3
    import os
    import sys
    import time

    destination = sys.argv[-1]
    with open(destination, "wb") as handle:
        handle.write(b"\\x00" * 4096)  # a partial encode
    mode = os.environ.get("SATAR_TEST_FFMPEG", "fail")
    if mode == "slow":
        time.sleep(60)
    if mode == "fail":
        sys.stderr.write("fake ffmpeg: encoder died\\n")
        raise SystemExit(1)
    raise SystemExit(0)
'''
)


class AtomicBurnTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = self._tmp.name
        self.ffmpeg = self._script("ffmpeg", FAKE_FFMPEG)
        self.ffprobe = self._script("ffprobe", FAKE_FFPROBE)
        self.video = self._touch("in.mp4")
        self.subtitles = self._touch("caps.ass")
        self.output = os.path.join(self.tmp, "out.mp4")

    def tearDown(self):
        self._tmp.cleanup()

    def _script(self, name, body):
        path = os.path.join(self.tmp, name)
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(body)
        os.chmod(path, 0o755)
        return path

    def _touch(self, name):
        path = os.path.join(self.tmp, name)
        with open(path, "wb") as handle:
            handle.write(b"x")
        return path

    def _env(self, mode):
        return {
            "SATAR_FFMPEG": self.ffmpeg,
            "SATAR_FFPROBE": self.ffprobe,
            "SATAR_TEST_FFMPEG": mode,
        }

    def _leftovers(self):
        return sorted(
            name
            for name in os.listdir(self.tmp)
            if name.endswith(".mp4") and name != "in.mp4" and name != "out.mp4"
        )

    def test_a_failed_burn_leaves_nothing_at_the_destination(self):
        with mock.patch.dict(os.environ, self._env("fail")):
            with self.assertRaises(FfmpegError):
                burn(self.video, self.subtitles, self.output)
        self.assertFalse(os.path.exists(self.output))
        self.assertEqual(self._leftovers(), [])

    def test_a_failed_burn_keeps_the_previous_file(self):
        with open(self.output, "wb") as handle:
            handle.write(b"the last good export")
        with mock.patch.dict(os.environ, self._env("fail")):
            with self.assertRaises(FfmpegError):
                burn(self.video, self.subtitles, self.output)
        with open(self.output, "rb") as handle:
            self.assertEqual(handle.read(), b"the last good export")
        self.assertEqual(self._leftovers(), [])

    def test_a_successful_burn_lands_at_the_destination(self):
        with mock.patch.dict(os.environ, self._env("ok")):
            burn(self.video, self.subtitles, self.output)
        self.assertTrue(os.path.exists(self.output))
        self.assertEqual(os.path.getsize(self.output), 4096)
        self.assertEqual(self._leftovers(), [])

    def test_the_finished_video_keeps_the_usual_permissions(self):
        # mkstemp makes 0600; the file it becomes is the user's export.
        with mock.patch.dict(os.environ, self._env("ok")):
            burn(self.video, self.subtitles, self.output)
        mode = os.stat(self.output).st_mode & 0o777
        mask = os.umask(0)
        os.umask(mask)
        self.assertEqual(mode, 0o666 & ~mask)

    def test_sigint_leaves_nothing_at_the_destination(self):
        script = (
            "import sys\n"
            "from satar.burn import burn\n"
            "burn(%r, %r, %r)\n" % (self.video, self.subtitles, self.output)
        )
        env = dict(os.environ)
        env.update(self._env("slow"))
        env["PYTHONPATH"] = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        process = subprocess.Popen([sys.executable, "-c", script], env=env)
        try:
            deadline = time.time() + 20
            while time.time() < deadline and not self._leftovers():
                if process.poll() is not None:
                    break
                time.sleep(0.05)
            process.send_signal(signal.SIGINT)
            process.wait(timeout=20)
        finally:
            if process.poll() is None:
                process.kill()
                process.wait(timeout=10)
        self.assertFalse(os.path.exists(self.output))
        self.assertEqual(self._leftovers(), [])


@unittest.skipUnless(have_ffmpeg(), "ffmpeg with libass is not installed")
class RealBurnTests(unittest.TestCase):
    def test_a_real_burn_still_writes_the_video(self):
        from .helpers import make_video

        with tempfile.TemporaryDirectory() as tmp:
            video = make_video(os.path.join(tmp, "in.mp4"), seconds=1.0, size="320x240")
            subs = os.path.join(tmp, "caps.ass")
            with open(subs, "w", encoding="utf-8") as handle:
                handle.write(
                    "[Script Info]\nScriptType: v4.00+\nPlayResX: 320\nPlayResY: 240\n"
                    "\n[V4+ Styles]\n"
                    "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, "
                    "OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, "
                    "ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, "
                    "Alignment, MarginL, MarginR, MarginV, Encoding\n"
                    "Style: Caption,Arial,28,&H00FFFFFF,&H00FFFFFF,&H00000000,"
                    "&H80000000,0,0,0,0,100,100,0,0,1,1,0,2,10,10,10,1\n"
                    "\n[Events]\n"
                    "Format: Layer, Start, End, Style, Name, MarginL, MarginR, "
                    "MarginV, Effect, Text\n"
                    "Dialogue: 0,0:00:00.00,0:00:01.00,Caption,,0,0,0,,test\n"
                )
            out = os.path.join(tmp, "out.mp4")
            burn(video, subs, out)
            self.assertTrue(os.path.exists(out))
            self.assertGreater(os.path.getsize(out), 1000)
            self.assertEqual(
                [name for name in os.listdir(tmp) if ".part" in name], []
            )


if __name__ == "__main__":
    unittest.main()
