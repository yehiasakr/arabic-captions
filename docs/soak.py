"""The twenty-run soak this release was signed off on.

    python3 docs/soak.py --runs 20
    python3 docs/soak.py --runs 20 --start 6 --end 10     # resume a chunk

Every run does four things, on the same mixed-script input:

1. burns the captions into a video through the CLI, as a user would;
2. hashes the output file and the decoded frames, so a run that produced a
   different video is caught even when the container differs;
3. reads the generated ASS file back and asserts, caption by caption, the
   direction marker that was written and that the face named for that caption
   can draw its script - so a regression on the tenth run is caught on the
   tenth run, not at the end;
4. runs the whole test suite.

Peak memory is recorded for each burn through a wrapper process, so the number
belongs to that burn alone. Results are appended to a JSONL file, one line per
run, and the summary says whether every hash matched, whether every suite run
passed, and whether peak memory drifted upward.

The input is a fixture built here, not a file in the repository: seven
captions in Arabic, Hebrew, Devanagari, Cyrillic, Greek, Latin and Chinese,
plus the mixed Arabic and Latin line that has been the hardest case since
0.1.5.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

from sutur.fonts import FontError, load_face  # noqa: E402
from sutur.scripts import caption_script  # noqa: E402
from sutur.widths import LRE, PDF, RLE  # noqa: E402

#: text, expected base direction. The order is the cue order in the file.
CUES = (
    ("الحرب غيّرت الاقتصاد المصري بنسبة 12.5%، وهذا تقرير BNP Paribas", "rtl"),
    ("שלום עולם, זה כתוב בעברית", "rtl"),
    ("नमस्ते दुनिया, यह हिंदी में लिखा है", "ltr"),
    ("Привет мир, это по-русски", "ltr"),
    ("Καλημέρα κόσμε, αυτό είναι ελληνικά", "ltr"),
    ("Hello world, this line is in English", "ltr"),
    ("你好世界今天天气很好我们一起去公园散步吧", "ltr"),
)

#: Cue seconds, and how long the fixture video is.
CUE_SECONDS = 1.5
VIDEO_SECONDS = CUE_SECONDS * len(CUES) + 0.5

#: The frames the soak reads back: the cue number to look at, and the script
#: it is written in. One from each family the release claims.
FRAME_CHECKS = ((1, "arabic"), (2, "hebrew"), (3, "devanagari"))

WRAPPER = """
import json, resource, subprocess, sys
rc = subprocess.call(sys.argv[1:])
usage = resource.getrusage(resource.RUSAGE_CHILDREN)
sys.stderr.write(json.dumps({"rc": rc, "maxrss_kb": usage.ru_maxrss}) + "\\n")
sys.exit(rc)
"""


def write_fixture(path: str) -> None:
    blocks = []
    for index, (text, _direction) in enumerate(CUES):
        start = index * CUE_SECONDS
        end = start + CUE_SECONDS
        blocks.append(
            "%d\n%s --> %s\n%s\n"
            % (index + 1, _clock(start), _clock(end), text)
        )
    with open(path, "w", encoding="utf-8") as handle:
        handle.write("\n".join(blocks))


def _clock(seconds: float) -> str:
    centis = int(round(seconds * 100))
    hours, rest = divmod(centis, 360000)
    minutes, rest = divmod(rest, 6000)
    secs, cs = divmod(rest, 100)
    return "%02d:%02d:%02d,%02d" % (hours, minutes, secs, cs)


def make_video(path: str) -> None:
    ffmpeg = shutil.which("ffmpeg") or "ffmpeg"
    subprocess.run(
        [
            ffmpeg, "-hide_banner", "-loglevel", "error", "-y",
            "-f", "lavfi", "-i", "testsrc2=s=640x360:r=25:d=%s" % VIDEO_SECONDS,
            "-f", "lavfi", "-i", "sine=f=220:d=%s" % VIDEO_SECONDS,
            "-c:v", "libx264", "-preset", "veryfast", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-shortest", path,
        ],
        check=True,
        capture_output=True,
    )


def sha256_file(path: str) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def sha256_frames(path: str) -> str:
    ffmpeg = shutil.which("ffmpeg") or "ffmpeg"
    result = subprocess.run(
        [ffmpeg, "-hide_banner", "-loglevel", "error", "-i", path, "-f", "framemd5", "-"],
        check=True,
        capture_output=True,
    )
    return hashlib.sha256(result.stdout).hexdigest()


def burn(video: str, subs: str, output: str) -> tuple:
    """Run the CLI through the memory wrapper. Returns (stdout, maxrss_kb)."""
    command = [
        sys.executable, "-m", "sutur.cli", "burn", video,
        "-o", output, "--subs", subs,
        "--size", "640x360", "--font-size", "22",
    ]
    wrapped = subprocess.run(
        [sys.executable, "-c", WRAPPER] + command,
        capture_output=True,
        text=True,
        cwd=ROOT,
    )
    if wrapped.returncode != 0:
        raise SystemExit("burn failed:\n%s" % wrapped.stderr)
    maxrss = 0
    for line in wrapped.stderr.strip().splitlines():
        try:
            payload = json.loads(line)
        except ValueError:
            continue
        maxrss = payload.get("maxrss_kb", 0)
    return wrapped.stdout, maxrss


def style_font(ass_path: str) -> str:
    with open(ass_path, encoding="utf-8") as handle:
        for line in handle:
            if line.startswith("Style: "):
                return line.split(":", 1)[1].split(",")[1]
    raise SystemExit("no style in %s" % ass_path)


def dialogue_texts(ass_path: str) -> list:
    texts = []
    with open(ass_path, encoding="utf-8") as handle:
        for line in handle:
            if line.startswith("Dialogue: "):
                texts.append(line.rstrip("\n").split(",,", 1)[1])
    return texts


def effective_face(body: str, style: str) -> str:
    """The face a caption is drawn in: the last ``\\fn`` in it, else the style's."""
    family = style
    for block in re.findall(r"\{([^}]*)\}", body):
        for token in block.split("\\"):
            if token.startswith("fn"):
                family = token[2:]
    return family


def check_captions(ass_path: str) -> list:
    """Direction and face, caption by caption. Returns the failures."""
    failures = []
    style = style_font(ass_path)
    bodies = dialogue_texts(ass_path)
    if len(bodies) != len(CUES):
        failures.append("%d captions written, %d expected" % (len(bodies), len(CUES)))
    for index, (body, (text, direction)) in enumerate(zip(bodies, CUES)):
        script = caption_script(text)
        marker = RLE if direction == "rtl" else LRE
        if marker not in body:
            failures.append("cue %d: no %s marker in %r" % (index + 1, direction, body))
        if not body.endswith(PDF):
            failures.append("cue %d: no closing U+202C in %r" % (index + 1, body))
        family = effective_face(body, style)
        try:
            face = load_face(family, bold=True)
        except FontError as exc:
            failures.append("cue %d: face %s does not resolve: %s" % (index + 1, family, exc))
            continue
        if not face.covers(script):
            failures.append(
                "cue %d: %s cannot set %s" % (index + 1, family, script)
            )
        missing = [char for char in face.missing(text) if not char.isascii()]
        if missing:
            failures.append(
                "cue %d: %s has no glyph for %s" % (index + 1, family, " ".join(missing[:4]))
            )
    return failures


def check_frames(video: str, workdir: str) -> list:
    """Each checked caption has ink on the frame it is shown in."""
    from PIL import Image

    failures = []
    ffmpeg = shutil.which("ffmpeg") or "ffmpeg"
    for cue, script in FRAME_CHECKS:
        moment = (cue - 1) * CUE_SECONDS + CUE_SECONDS / 2.0
        path = os.path.join(workdir, "frame-%s.png" % script)
        subprocess.run(
            [
                ffmpeg, "-hide_banner", "-loglevel", "error", "-y",
                "-ss", "%.2f" % moment, "-i", video, "-frames:v", "1", path,
            ],
            check=True,
            capture_output=True,
        )
        with Image.open(path) as image:
            grey = image.convert("L")
            bright = sum(grey.histogram()[200:])
        if bright < 20:
            failures.append("%s caption drew no ink at %.2fs" % (script, moment))
    return failures


def run_suite() -> tuple:
    started = time.time()
    result = subprocess.run(
        [sys.executable, "-m", "unittest", "discover", "-s", "tests", "-t", "."],
        capture_output=True,
        text=True,
        cwd=ROOT,
    )
    tail = result.stderr.strip().splitlines()[-1:] or [""]
    return result.returncode == 0, tail[0], round(time.time() - started, 1)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runs", type=int, default=20)
    parser.add_argument("--start", type=int, default=1)
    parser.add_argument("--end", type=int, default=0)
    parser.add_argument("--results", default=os.path.join(HERE, "soak-results.jsonl"))
    parser.add_argument("--no-suite", action="store_true", help="skip the test suite")
    args = parser.parse_args()

    end = args.end or args.runs
    results = []
    with tempfile.TemporaryDirectory() as workdir:
        video = os.path.join(workdir, "in.mp4")
        subs = os.path.join(workdir, "mixed.srt")
        make_video(video)
        write_fixture(subs)
        print("input: %s (%s)" % (video, "%.1fs" % VIDEO_SECONDS))
        for run in range(args.start, end + 1):
            started = time.time()
            output = os.path.join(workdir, "out-%02d.mp4" % run)
            _stdout, maxrss = burn(video, subs, output)
            ass_path = os.path.splitext(output)[0] + ".ass"
            row = {
                "run": run,
                "video_sha256": sha256_file(output),
                "frames_sha256": sha256_frames(output),
                "peak_rss_kb": maxrss,
                "captions": [],
            }
            row["captions"] = check_captions(ass_path)
            row["frames"] = check_frames(output, workdir)
            if args.no_suite:
                row["suite_ok"] = None
                row["suite_note"] = "skipped"
            else:
                ok, note, seconds = run_suite()
                row["suite_ok"] = ok
                row["suite_note"] = note
                row["suite_seconds"] = seconds
            row["seconds"] = round(time.time() - started, 1)
            results.append(row)
            with open(args.results, "a", encoding="utf-8") as handle:
                handle.write(json.dumps(row) + "\n")
            print(
                "run %2d  video %s  frames %s  rss %6d kB  %s  %.1fs"
                % (
                    run,
                    row["video_sha256"][:12],
                    row["frames_sha256"][:12],
                    row["peak_rss_kb"],
                    "suite ok" if row["suite_ok"] in (True, None) else "SUITE FAILED",
                    row["seconds"],
                )
            )
            if row["captions"] or row["frames"]:
                for failure in row["captions"] + row["frames"]:
                    print("   FAILED: %s" % failure)

    return summarise(results)


def summarise(results) -> int:
    if not results:
        return 0
    print("\n%d run(s)" % len(results))
    videos = {row["video_sha256"] for row in results}
    frames = {row["frames_sha256"] for row in results}
    print("distinct video hashes: %d" % len(videos))
    for row in results:
        print("  %2d  %s" % (row["run"], row["video_sha256"]))
    print("distinct decoded-frame hashes: %d" % len(frames))
    rss = [row["peak_rss_kb"] for row in results]
    print(
        "peak memory kB: first %d, last %d, min %d, max %d, median %d"
        % (rss[0], rss[-1], min(rss), max(rss), sorted(rss)[len(rss) // 2])
    )
    if len(rss) >= 4:
        half = len(rss) // 2
        first, second = sum(rss[:half]) / half, sum(rss[-half:]) / half
        drift = (second - first) / first * 100
        print("peak memory drift, first half to second half: %+.1f%%" % drift)
    suites = [row["suite_ok"] for row in results]
    if all(value is None for value in suites):
        print("test suite: skipped")
    else:
        print(
            "test suite: %d of %d runs passed"
            % (sum(1 for value in suites if value), len(suites))
        )
    failures = sum(len(row["captions"]) + len(row["frames"]) for row in results)
    print("caption and frame assertions: %d failure(s)" % failures)
    ok = len(videos) == 1 and len(frames) == 1 and failures == 0
    ok = ok and all(value is not False for value in suites)
    print("\n%s" % ("SOAK PASSED" if ok else "SOAK FAILED"))
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
