"""A local web page for the whole chain: one command, one page, nothing leaves the machine.

``sutur ui`` starts a small server on this computer and opens a browser at it.
Someone drags in a video or a subtitle file, picks a target language, watches
the steps, and downloads the subtitle file and the Word file. Everything runs
locally with the same functions the command line uses; the server only talks to
the browser on the loopback interface.

The page exists in Arabic and English. Every string is a key in ``STRINGS``
with both languages beside each other, so the two pages cannot drift apart, and
an Arabic browser gets the Arabic page with a right-to-left layout.

Standard library only: no web framework, no new dependency.
"""

from __future__ import annotations

import json
import os
import re
import tempfile
import threading
import time
import uuid
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Dict, List, Optional, Tuple

__all__ = ["serve", "Job", "JobManager", "render_page", "STRINGS", "pick_language"]

VIDEO_SUFFIXES = {".mp4", ".mov", ".mkv", ".webm", ".m4v", ".avi", ".mpeg", ".mpg", ".wav", ".mp3", ".m4a", ".aac", ".flac", ".ogg", ".opus"}
SUBTITLE_SUFFIXES = {".srt", ".vtt"}

# Every string on the page and in the job messages, English and Arabic side by
# side. Adding a key means adding both languages in the same line.
STRINGS: Dict[str, Tuple[str, str]] = {
    "title": ("sutur", "سطور"),
    "lead": (
        "Subtitles from a video, and a translation if you want one. Everything runs on this computer.",
        "ترجمة من فيديو، وترجمة لغوية إن أردت. كل شيء يعمل على هذا الجهاز.",
    ),
    "drop_title": ("Drop a video or a subtitle file here", "أفلت فيديو أو ملف ترجمة هنا"),
    "drop_hint": ("or click to choose one", "أو اضغط لاختيار ملف"),
    "translate_into": ("Translate into", "الترجمة إلى"),
    "no_translation": ("No translation, just subtitles", "بلا ترجمة، ترجمة مكتوبة فقط"),
    "audio_is_in": ("The audio is in", "الصوت باللغة"),
    "detect": ("Detect it for me", "اكتشفها لي"),
    "start": ("Start", "ابدأ"),
    "first_run": (
        "The first run downloads a 484 MB speech model once, then everything works offline.",
        "أول تشغيل ينزّل نموذجًا للكلام بحجم 484 ميغابايت مرة واحدة، وبعدها يعمل كل شيء بلا إنترنت.",
    ),
    "model_label": ("Speech model", "نموذج الكلام"),
    "model_small": ("small, 484 MB", "small، 484 ميغابايت"),
    "model_medium": ("medium, about 1.5 GB", "medium، نحو 1.5 غيغابايت"),
    "model_large": ("large-v3, about 3.1 GB", "large-v3، نحو 3.1 غيغابايت"),
    "model_note": (
        "Bigger is slower and needs more memory: medium wants several GB, large-v3 more. On a machine without that memory the model fails with a message saying so; it does not fall back silently.",
        "الأكبر أبطأ ويحتاج ذاكرة أكثر: medium يحتاج عدة غيغابايتات وlarge-v3 أكثر. وعلى جهاز بلا هذه الذاكرة يفشل النموذج برسالة توضح ذلك، ولا يتراجع بصمت.",
    ),
    "draft_note": (
        "You get a draft to correct against the audio, not a finished transcript.",
        "تحصل على مسودة تصحّحها على الصوت، لا على نص نهائي.",
    ),
    "uploading": ("uploading", "جارٍ الإرسال"),
    "server_refused": ("The server could not take the file. Try again.", "لم يستقبل الخادم الملف. جرّب مرة أخرى."),
    "stopped": ("stopped", "توقف"),
    "done": ("done", "تم"),
    "time_left": ("about %ss left", "باقٍ نحو %s ثانية"),
    "switch": ("العربية", "English"),
    "lang_switch_title": ("Switch the page to Arabic", "Switch the page to English"),
    # steps
    "step_waiting": ("waiting", "في الانتظار"),
    "step_reading": ("reading the file", "قراءة الملف"),
    "step_transcribing": ("transcribing", "النسخ الصوتي"),
    "step_translating": ("translating", "الترجمة"),
    "step_writing": ("writing the files", "كتابة الملفات"),
    "step_done": ("done", "تم"),
    "step_stopped": ("stopped", "توقف"),
    # what a job says while it works
    "msg_listening": ("listening to the audio", "الاستماع إلى الصوت"),
    "msg_pack": ("getting the language pack ready", "تجهيز حزمة اللغة"),
    "kind_original": ("the original transcript", "النص الأصلي"),
    "kind_subtitles": ("subtitles", "ترجمة مكتوبة"),
    "kind_word": ("Word file", "ملف وورد"),
    # errors
    "err_not_media": (
        "%s is not a video or a subtitle file. Drop an .mp4, .mov, .mkv, .wav, .mp3, .srt or .vtt.",
        "%s ليس فيديو ولا ملف ترجمة. أفلت ملف .mp4 أو .mov أو .mkv أو .wav أو .mp3 أو .srt أو .vtt.",
    ),
    "err_no_subtitles": (
        "%s has no subtitles in it. If it is a video, upload the video instead and sutur will listen to it.",
        "لا توجد ترجمة داخل %s. إن كان فيديو، أفلت الفيديو نفسه وسيستمع إليه سطور.",
    ),
    "err_no_speech": (
        "no speech was found in %s. If people are talking on it, try again with a bigger model: sutur transcribe %s -o out.srt --model medium",
        "لم يُعثر على كلام في %s. إن كان فيه حديث، جرّب نموذجًا أكبر: sutur transcribe %s -o out.srt --model medium",
    ),
    "err_no_space": ("This computer ran out of disk space. Free some up and try again.", "لا توجد مساحة كافية على القرص. فرّغ مساحة ثم أعد المحاولة."),
    "err_permission": ("sutur is not allowed to read or write that file. Try a file in your home folder.", "لا يملك سطور إذنًا لقراءة هذا الملف أو كتابته. جرّب ملفًا داخل مجلد المستخدم."),
    "err_translate_tail": ("You can still download the subtitles in the original language.", "يمكنك تنزيل الترجمة المكتوبة بلغتها الأصلية على أي حال."),
    "err_generic": ("Something went wrong: %s", "حدث خطأ: %s"),
}


def T(lang: str, key: str, *args) -> str:
    """One string in one language, with %s filled in if it has any."""
    english, arabic = STRINGS[key]
    text = arabic if lang == "ar" else english
    return text % args if args else text


def pick_language(accept_language: str = "", requested: str = "") -> str:
    """Arabic for an Arabic browser, unless the page was asked for in English."""
    if requested in ("ar", "en"):
        return requested
    first = (accept_language or "").split(",")[0].strip().lower()
    return "ar" if first.startswith("ar") else "en"


class Job:
    """One upload on its way through the chain."""

    def __init__(self, name: str, target: str, source: str, keep_original: bool, lang: str = "en", model: str = ""):
        self.id = uuid.uuid4().hex[:12]
        self.name = name
        self.target = target
        self.source = source
        self.model = model
        self.keep_original = keep_original
        self.lang = lang
        self.step_key = "step_waiting"
        self.progress = 0.0
        self.message = ""
        self.error = ""
        self.files: List[Dict[str, str]] = []
        self.started = time.time()
        self.finished = 0.0
        self.done = False

    def set_step(self, key: str, progress: float, message: str = "") -> None:
        self.step_key = key
        self.progress = progress
        if message:
            self.message = message

    def as_dict(self) -> Dict:
        elapsed = (self.finished or time.time()) - self.started
        remaining = None
        if 0.02 < self.progress < 0.99:
            remaining = max(0.0, elapsed * (1.0 - self.progress) / self.progress)
        return {
            "id": self.id,
            "name": self.name,
            "step": T(self.lang, self.step_key),
            "progress": round(self.progress, 3),
            "message": self.message,
            "error": self.error,
            "done": self.done,
            "elapsed": round(elapsed, 1),
            "remaining": None if remaining is None else round(remaining, 1),
            "files": self.files,
            "lang": self.lang,
        }


class JobManager:
    """Runs jobs one at a time in a worker thread."""

    def __init__(self, work_root: Optional[str] = None, runner=None):
        self.work_root = work_root or tempfile.mkdtemp(prefix="sutur-ui-")
        self.jobs: Dict[str, Job] = {}
        self.runner = runner or self._run
        self._lock = threading.Lock()

    def create(self, name: str, upload_path: str, target: str, source: str = "", keep_original: bool = False, lang: str = "en", model: str = "") -> Job:
        job = Job(name, target, source, keep_original, lang, model)
        with self._lock:
            self.jobs[job.id] = job
        folder = os.path.join(self.work_root, job.id)
        os.makedirs(folder, exist_ok=True)
        job.folder = folder
        job.upload = upload_path
        thread = threading.Thread(target=self.runner, args=(job,), daemon=True)
        thread.start()
        return job

    def get(self, job_id: str) -> Optional[Job]:
        return self.jobs.get(job_id)

    # -- the chain ---------------------------------------------------------

    def _run(self, job: Job) -> None:
        try:
            self._chain(job)
        except Exception as exc:  # the page must never show a traceback
            job.error = _plain_error(exc, job.lang)
            job.set_step("step_stopped", job.progress)
            job.done = True
            job.finished = time.time()
        else:
            job.set_step("step_done", 1.0)
            job.done = True
            job.finished = time.time()

    def _chain(self, job: Job) -> None:
        from .docx import write_docx
        from .presets import preset_for_size
        from .scripts import caption_script, is_rtl_script
        from .subtitles import parse_srt
        from .transcribe import (
            TranscribeError,
            language_name,
            segments_to_cues,
            transcribe,
            write_srt,
        )
        from .widths import MeasurerChooser

        suffix = os.path.splitext(job.name)[1].lower()
        job.set_step("step_reading", 0.02)
        transcript = None
        cues = []
        if suffix in SUBTITLE_SUFFIXES:
            with open(job.upload, encoding="utf-8", errors="replace") as handle:
                cues = parse_srt(handle.read())
            if not cues:
                raise ValueError(T(job.lang, "err_no_subtitles", job.name))
        elif suffix in VIDEO_SUFFIXES:
            def progress(update):
                if isinstance(update, str):
                    job.set_step("step_transcribing", max(job.progress, 0.05), update)
                elif hasattr(update, "end") and transcript is not None:
                    share = min(1.0, float(update.end) / max(transcript.duration, 0.1))
                    job.set_step("step_transcribing", 0.05 + 0.65 * share)

            job.set_step("step_transcribing", 0.05, T(job.lang, "msg_listening"))
            transcript = transcribe(
                job.upload,
                model=job.model or None,
                language=job.source or None,
                on_progress=progress,
            )
            if not transcript.segments:
                raise TranscribeError(T(job.lang, "err_no_speech", job.name, job.name))
            frame = (1080, 1920)
            try:
                from .burn import probe_size

                width, height = probe_size(job.upload)
                frame = (width, height)
            except Exception:
                pass
            preset = preset_for_size(frame[0], frame[1])
            chooser = MeasurerChooser()
            cues = segments_to_cues(
                transcript, chooser.measurer_for, preset.max_text_width, preset.max_lines
            )
        else:
            raise ValueError(T(job.lang, "err_not_media", job.name))

        base = os.path.splitext(job.name)[0] or "transcript"
        original_srt = os.path.join(job.folder, "%s.srt" % base)
        write_srt(cues, original_srt)
        job.files.append(
            {"name": "%s.srt" % base, "path": original_srt, "kind": T(job.lang, "kind_original")}
        )

        language = getattr(transcript, "language", "") or job.source or ""
        preset = preset_for_size(1080, 1920)
        chooser = MeasurerChooser()
        right_to_left = is_rtl_script(caption_script(" ".join(cue.text for cue in cues)))

        if job.target:
            from .translate import TranslateError, ensure_pair, translate_cues

            job.set_step("step_translating", 0.72, T(job.lang, "msg_pack"))
            source = job.source or language or "ar"
            try:
                ensure_pair(
                    source,
                    job.target,
                    on_progress=lambda text: job.set_step("step_translating", 0.75, text),
                )
                translated, texts, _splits = translate_cues(
                    cues, source, job.target, chooser.measurer_for,
                    preset.max_text_width, preset.max_lines,
                )
            except TranslateError as exc:
                raise TranslateError("%s %s" % (exc, T(job.lang, "err_translate_tail")))
            translated_srt = os.path.join(job.folder, "%s-%s.srt" % (base, job.target))
            write_srt(translated, translated_srt)
            job.files.append(
                {"name": "%s-%s.srt" % (base, job.target), "path": translated_srt, "kind": T(job.lang, "kind_subtitles")}
            )
            job.set_step("step_writing", 0.95)
            both = os.path.join(job.folder, "%s-both.docx" % base)
            write_docx(
                cues,
                both,
                title=base,
                language=language_name(source),
                target_language=language_name(job.target),
                translations=[[text] for text in texts],
                right_to_left=right_to_left,
            )
            job.files.append({"name": "%s-both.docx" % base, "path": both, "kind": T(job.lang, "kind_word")})
        else:
            job.set_step("step_writing", 0.9)
            word = os.path.join(job.folder, "%s.docx" % base)
            write_docx(
                cues,
                word,
                title=base,
                language=language_name(language),
                right_to_left=right_to_left,
            )
            job.files.append({"name": "%s.docx" % base, "path": word, "kind": T(job.lang, "kind_word")})


def _plain_error(exc: Exception, lang: str = "en") -> str:
    """An error a person can act on, never a traceback."""
    text = str(exc).strip() or exc.__class__.__name__
    if "No space left" in text:
        return T(lang, "err_no_space")
    if "Permission denied" in text:
        return T(lang, "err_permission")
    # the chain raises messages already written for a person, in the page's
    # language, so they are passed through as they are
    if any(ord(character) > 0x05FF for character in text) or not text.startswith(("Traceback", "<")):
        return text
    return T(lang, "err_generic", text)


def render_page(lang: str = "en") -> str:
    """The page, in one language, laid out for it."""
    direction = "rtl" if lang == "ar" else "ltr"
    other = "en" if lang == "ar" else "ar"
    strings = {key: (value[1] if lang == "ar" else value[0]) for key, value in STRINGS.items()}
    for key, value in strings.items():
        strings[key] = value
    payload = json.dumps(strings, ensure_ascii=False)
    font = (
        '"Noto Naskh Arabic", "Noto Sans Arabic", "Segoe UI", Tahoma, sans-serif'
        if lang == "ar"
        else 'system-ui, -apple-system, "Segoe UI", sans-serif'
    )
    return """<!doctype html>
<html lang="%(lang)s" dir="%(direction)s"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>%(title)s</title>
<style>
 :root { color-scheme: light dark; }
 body { font: 16px/1.6 %(font)s; margin: 0; padding: 2rem 1rem; background: #faf9f7; color: #1c1c1c; direction: %(direction)s; }
 main { max-width: 40rem; margin: 0 auto; position: relative; }
 h1 { font-size: 1.6rem; margin: 0 0 .25rem; }
 .switch { position: absolute; inset-inline-end: 0; top: .2rem; font-size: .95rem; }
 .switch a { color: #2f6f4f; text-decoration: none; border: 1px solid #cfc9c0; border-radius: 999px; padding: .2rem .7rem; }
 p.lead { color: #555; margin: 0 0 1.5rem; }
 #drop { border: 2px dashed #b9b4ac; border-radius: 12px; padding: 2.5rem 1rem; text-align: center; background: #fff; cursor: pointer; }
 #drop.over { border-color: #2f6f4f; background: #f1f7f3; }
 #drop strong { display: block; font-size: 1.05rem; margin-bottom: .25rem; }
 label { display: block; margin: 1.25rem 0 .35rem; font-weight: 600; }
 select, button { font: inherit; padding: .5rem .6rem; border-radius: 8px; border: 1px solid #b9b4ac; background: #fff; }
 button.go { background: #2f6f4f; color: #fff; border: none; padding: .7rem 1.4rem; font-weight: 600; cursor: pointer; }
 button.go:disabled { background: #9bb3a6; cursor: default; }
 #status { margin-top: 1.5rem; }
 .bar { height: 10px; background: #e6e2db; border-radius: 6px; overflow: hidden; }
 .bar span { display: block; height: 100%%; width: 0; background: #2f6f4f; transition: width .3s; }
 .step { margin-top: .5rem; font-variant-numeric: tabular-nums; }
 .note { color: #666; font-size: .92rem; margin: .5rem 0 0; }
 .err { color: #8c2f2f; background: #fbeceb; border-radius: 8px; padding: .75rem 1rem; margin-top: 1rem; }
 ul.files { list-style: none; padding: 0; margin: 1rem 0 0; }
 ul.files li { margin: .4rem 0; }
 ul.files a { color: #2f6f4f; font-weight: 600; }
 small { color: #666; }
</style></head>
<body><main>
<div class="switch"><a href="?lang=%(other)s" title="%(lang_switch_title)s">%(switch)s</a></div>
<h1>%(title)s</h1>
<p class="lead">%(lead)s</p>

<div id="drop">
  <strong>%(drop_title)s</strong>
  <small>%(drop_hint)s &middot; .mp4 .mov .mkv .wav .mp3 .srt .vtt</small>
  <input id="file" type="file" hidden accept="video/*,audio/*,.srt,.vtt">
</div>

<label for="target">%(translate_into)s</label>
<select id="target">
  <option value="">%(no_translation)s</option>
  <option value="en">English</option>
  <option value="ar">العربية</option>
  <option value="fr">Français</option>
  <option value="es">Español</option>
  <option value="de">Deutsch</option>
</select>

<label for="source">%(audio_is_in)s</label>
<select id="source">
  <option value="">%(detect)s</option>
  <option value="ar">العربية</option>
  <option value="en">English</option>
  <option value="fr">Français</option>
  <option value="es">Español</option>
  <option value="de">Deutsch</option>
</select>

<label for="model">%(model_label)s</label>
<select id="model">
  <option value="small" selected>%(model_small)s</option>
  <option value="medium">%(model_medium)s</option>
  <option value="large-v3">%(model_large)s</option>
</select>
<p class="note">%(model_note)s</p>

<p><button class="go" id="go" disabled>%(start)s</button></p>
<p class="note">%(first_run)s<br>%(draft_note)s</p>

<div id="status"></div>
</main>
<script>
const T = %(payload)s;
const LANG = %(lang_json)s;
const drop = document.getElementById('drop');
const input = document.getElementById('file');
const go = document.getElementById('go');
const status = document.getElementById('status');
let chosen = null;

drop.addEventListener('click', () => input.click());
drop.addEventListener('dragover', (e) => { e.preventDefault(); drop.classList.add('over'); });
drop.addEventListener('dragleave', () => drop.classList.remove('over'));
drop.addEventListener('drop', (e) => {
  e.preventDefault(); drop.classList.remove('over');
  if (e.dataTransfer.files.length) pick(e.dataTransfer.files[0]);
});
input.addEventListener('change', () => { if (input.files.length) pick(input.files[0]); });

function pick(file) {
  chosen = file;
  drop.querySelector('strong').textContent = file.name;
  go.disabled = false;
  status.innerHTML = '';
}

go.addEventListener('click', async () => {
  if (!chosen) return;
  go.disabled = true;
  const body = new FormData();
  body.append('file', chosen);
  body.append('target', document.getElementById('target').value);
  body.append('source', document.getElementById('source').value);
  body.append('lang', LANG);
  body.append('model', document.getElementById('model').value);
  status.innerHTML = '<div class="bar"><span></span></div><div class="step">' + T.uploading + '</div>';
  const response = await fetch('/api/jobs', { method: 'POST', body });
  if (!response.ok) {
    status.innerHTML = '<div class="err">' + T.server_refused + '</div>';
    go.disabled = false;
    return;
  }
  const job = await response.json();
  poll(job.id);
});

async function poll(id) {
  const response = await fetch('/api/jobs/' + id);
  const job = await response.json();
  const percent = Math.round(job.progress * 100);
  let line = job.step;
  if (job.message) line += ' &middot; ' + job.message;
  if (job.remaining) line += ' &middot; ' + T.time_left.replace('%%s', Math.ceil(job.remaining));
  if (job.done) line = job.error ? T.stopped : T.done;
  let extra = '';
  if (job.error) extra = '<div class="err">' + job.error + '</div>';
  if (job.files.length) {
    extra += '<ul class="files">' + job.files.map(f =>
      '<li><a href="/api/jobs/' + id + '/file/' + encodeURIComponent(f.name) + '">' + f.name + '</a> <small>' + f.kind + '</small></li>'
    ).join('') + '</ul>';
  }
  status.innerHTML = '<div class="bar"><span style="width:' + percent + '%%"></span></div>' +
    '<div class="step">' + line + '</div>' + extra;
  if (job.done) { go.disabled = false; return; }
  setTimeout(() => poll(id), 700);
}
</script>
</body></html>
""" % {
        "lang": lang,
        "direction": direction,
        "font": font,
        "title": strings["title"],
        "lead": strings["lead"],
        "drop_title": strings["drop_title"],
        "drop_hint": strings["drop_hint"],
        "translate_into": strings["translate_into"],
        "no_translation": strings["no_translation"],
        "audio_is_in": strings["audio_is_in"],
        "detect": strings["detect"],
        "start": strings["start"],
        "model_label": strings["model_label"],
        "model_small": strings["model_small"],
        "model_medium": strings["model_medium"],
        "model_large": strings["model_large"],
        "model_note": strings["model_note"],
        "first_run": strings["first_run"],
        "draft_note": strings["draft_note"],
        "switch": strings["switch"],
        "lang_switch_title": strings["lang_switch_title"],
        "other": other,
        "payload": payload,
        "lang_json": json.dumps(lang),
    }


PAGE = render_page("en")


def _multipart(body: bytes, content_type: str):
    """Pull the fields and the file out of a multipart body."""
    match = re.search(r"boundary=(?:\"([^\"]+)\"|([^;]+))", content_type or "")
    if not match:
        return {}, None
    boundary = (match.group(1) or match.group(2)).strip().encode()
    fields: Dict[str, str] = {}
    upload = None
    for part in body.split(b"--" + boundary):
        if b"\r\n\r\n" not in part:
            continue
        head, _, payload = part.partition(b"\r\n\r\n")
        payload = payload.rstrip(b"\r\n-")
        name_match = re.search(br'name="([^"]+)"', head)
        file_match = re.search(br'filename="([^"]*)"', head)
        if not name_match:
            continue
        name = name_match.group(1).decode()
        if file_match and file_match.group(1):
            upload = (file_match.group(1).decode(), payload)
        else:
            fields[name] = payload.decode("utf-8", "replace")
    return fields, upload


def make_handler(manager: JobManager, host: str):
    class Handler(BaseHTTPRequestHandler):
        server_version = "sutur"

        def log_message(self, *args):  # keep the terminal quiet
            pass

        def _send(self, code: int, body: bytes, content_type: str = "text/html; charset=utf-8"):
            self.send_response(code)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            path, _, query = self.path.partition("?")
            if path in ("/", "/index.html"):
                requested = ""
                for piece in query.split("&"):
                    if piece.startswith("lang="):
                        requested = piece.split("=", 1)[1]
                lang = pick_language(self.headers.get("Accept-Language", ""), requested)
                self._send(200, render_page(lang).encode("utf-8"))
                return
            match = re.match(r"^/api/jobs/([0-9a-f]+)$", path)
            if match:
                job = manager.get(match.group(1))
                if not job:
                    self._send(404, b'{"error":"no such job"}', "application/json")
                    return
                self._send(200, json.dumps(job.as_dict(), ensure_ascii=False).encode("utf-8"), "application/json")
                return
            match = re.match(r"^/api/jobs/([0-9a-f]+)/file/(.+)$", path)
            if match:
                job = manager.get(match.group(1))
                wanted = match.group(2)
                if not job:
                    self._send(404, b"no such job", "text/plain; charset=utf-8")
                    return
                for entry in job.files:
                    if entry["name"] == wanted and os.path.exists(entry["path"]):
                        with open(entry["path"], "rb") as handle:
                            data = handle.read()
                        self.send_response(200)
                        self.send_header("Content-Type", "application/octet-stream")
                        self.send_header(
                            "Content-Disposition", 'attachment; filename="%s"' % entry["name"]
                        )
                        self.send_header("Content-Length", str(len(data)))
                        self.end_headers()
                        self.wfile.write(data)
                        return
                self._send(404, b"no such file", "text/plain; charset=utf-8")
                return
            self._send(404, b"not found", "text/plain; charset=utf-8")

        def do_POST(self):
            path = self.path.partition("?")[0]
            if path != "/api/jobs":
                self._send(404, b"not found", "text/plain; charset=utf-8")
                return
            length = int(self.headers.get("Content-Length") or 0)
            if length <= 0 or length > 2_000_000_000:
                self._send(400, b'{"error":"no file"}', "application/json")
                return
            body = self.rfile.read(length)
            fields, upload = _multipart(body, self.headers.get("Content-Type", ""))
            if not upload or not upload[1]:
                self._send(400, b'{"error":"no file"}', "application/json")
                return
            filename, payload = upload
            folder = tempfile.mkdtemp(prefix="sutur-upload-")
            safe = os.path.basename(filename) or "upload"
            path = os.path.join(folder, safe)
            with open(path, "wb") as handle:
                handle.write(payload)
            lang = fields.get("lang") or pick_language(self.headers.get("Accept-Language", ""))
            job = manager.create(
                safe,
                path,
                target=fields.get("target", ""),
                source=fields.get("source", ""),
                lang=lang if lang in ("ar", "en") else "en",
                model=fields.get("model", ""),
            )
            self._send(200, json.dumps({"id": job.id}).encode("utf-8"), "application/json")

    return Handler


def serve(host: str = "127.0.0.1", port: int = 8765, open_browser: bool = True, manager: Optional[JobManager] = None):
    """Start the local server and, by default, open the page."""
    manager = manager or JobManager()
    handler = make_handler(manager, host)
    httpd = ThreadingHTTPServer((host, port), handler)
    address = "http://%s:%d/" % (host, httpd.server_address[1])
    if open_browser:
        threading.Thread(target=lambda: webbrowser.open(address), daemon=True).start()
    print("sutur is running at %s - press Ctrl+C to stop" % address)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        httpd.server_close()
    return httpd
