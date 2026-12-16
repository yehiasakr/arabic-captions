"""The local page: the server, the job manager, and the errors a person sees."""

import json
import os
import tempfile
import threading
import time
import unittest
import urllib.request
from http.server import ThreadingHTTPServer
from unittest import mock

from sutur import ui


def _start(manager):
    handler = ui.make_handler(manager, "127.0.0.1")
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    return httpd, "http://127.0.0.1:%d" % httpd.server_address[1]


class ServerTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.manager = ui.JobManager(work_root=self.folder.name, runner=lambda job: None)
        self.httpd, self.base = _start(self.manager)
        self.addCleanup(self.httpd.server_close)
        self.addCleanup(self.httpd.shutdown)

    def test_the_page_is_served(self):
        with urllib.request.urlopen(self.base + "/") as response:
            body = response.read().decode()
        self.assertEqual(response.status, 200)
        self.assertIn("Drop a video or a subtitle file here", body)
        self.assertIn("Everything runs on this computer", body)

    def test_an_unknown_path_is_a_404(self):
        with self.assertRaises(urllib.error.HTTPError) as caught:
            urllib.request.urlopen(self.base + "/nope")
        self.assertEqual(caught.exception.code, 404)

    def test_an_unknown_job_is_a_404(self):
        with self.assertRaises(urllib.error.HTTPError) as caught:
            urllib.request.urlopen(self.base + "/api/jobs/deadbeef")
        self.assertEqual(caught.exception.code, 404)

    def test_uploading_a_file_starts_a_job(self):
        boundary = "----suturtest"
        payload = (
            "--%s\r\nContent-Disposition: form-data; name=\"target\"\r\n\r\nen\r\n"
            "--%s\r\nContent-Disposition: form-data; name=\"file\"; filename=\"clip.srt\"\r\n"
            "Content-Type: text/plain\r\n\r\n1\n00:00:00,000 --> 00:00:02,000\nمرحبا\n\r\n"
            "--%s--\r\n" % (boundary, boundary, boundary)
        ).encode("utf-8")
        request = urllib.request.Request(
            self.base + "/api/jobs",
            data=payload,
            headers={"Content-Type": "multipart/form-data; boundary=" + boundary},
        )
        with urllib.request.urlopen(request) as response:
            job = json.loads(response.read().decode())
        self.assertIn("id", job)
        stored = self.manager.get(job["id"])
        self.assertIsNotNone(stored)
        self.assertEqual(stored.name, "clip.srt")
        self.assertEqual(stored.target, "en")

    def test_a_file_without_an_upload_is_refused(self):
        request = urllib.request.Request(
            self.base + "/api/jobs",
            data=b"nothing",
            headers={"Content-Type": "multipart/form-data; boundary=x"},
        )
        with self.assertRaises(urllib.error.HTTPError) as caught:
            urllib.request.urlopen(request)
        self.assertEqual(caught.exception.code, 400)


class JobTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)

    def _wait(self, job, timeout=10):
        deadline = time.time() + timeout
        while time.time() < deadline and not job.done:
            time.sleep(0.02)
        return job

    def test_a_subtitle_file_goes_through_and_produces_a_word_file(self):
        source = os.path.join(self.folder.name, "in.srt")
        with open(source, "w", encoding="utf-8") as handle:
            handle.write("1\n00:00:00,000 --> 00:00:02,000\nفي الشهر الأول من الحرب\n")
        manager = ui.JobManager(work_root=self.folder.name)
        job = self._wait(manager.create("in.srt", source, target=""))
        self.assertTrue(job.done)
        self.assertEqual(job.error, "")
        names = [entry["name"] for entry in job.files]
        # the extension is not doubled, and the first file is the original
        self.assertIn("in.srt", names)
        self.assertIn("in.docx", names)
        self.assertEqual(job.files[0]["kind"], "the original transcript")
        for entry in job.files:
            self.assertTrue(os.path.exists(entry["path"]))

    def test_a_translation_is_named_after_the_target_language(self):
        source = os.path.join(self.folder.name, "interview.srt")
        with open(source, "w", encoding="utf-8") as handle:
            handle.write("1\n00:00:00,000 --> 00:00:02,000\nفي الشهر الأول من الحرب\n")
        manager = ui.JobManager(work_root=self.folder.name)
        with mock.patch("sutur.ui.JobManager._chain", autospec=True) as chain:
            def fake(self_job, job):
                job.files.append({"name": "interview.srt", "path": source, "kind": "the original transcript"})
                job.files.append({"name": "interview-en.srt", "path": source, "kind": "subtitles"})
            chain.side_effect = fake
            job = manager.create("interview.srt", source, target="en")
            deadline = time.time() + 10
            while time.time() < deadline and not job.done:
                time.sleep(0.02)
        names = [entry["name"] for entry in job.files]
        self.assertEqual(names, ["interview.srt", "interview-en.srt"])

    def test_a_file_it_cannot_read_says_so_in_plain_words(self):
        source = os.path.join(self.folder.name, "notes.txt")
        with open(source, "w", encoding="utf-8") as handle:
            handle.write("hello")
        manager = ui.JobManager(work_root=self.folder.name)
        job = self._wait(manager.create("notes.txt", source, target=""))
        self.assertTrue(job.done)
        self.assertIn("not a video or a subtitle file", job.error)
        self.assertNotIn("Traceback", job.error)

    def test_an_empty_subtitle_file_says_what_to_do_instead(self):
        source = os.path.join(self.folder.name, "empty.srt")
        with open(source, "w", encoding="utf-8") as handle:
            handle.write("\n\n")
        manager = ui.JobManager(work_root=self.folder.name)
        job = self._wait(manager.create("empty.srt", source, target=""))
        self.assertTrue(job.done)
        self.assertIn("no subtitles in it", job.error)

    def test_progress_reports_a_step_and_a_time_left(self):
        job = ui.Job("clip.mp4", "en", "", False)
        job.set_step("step_transcribing", 0.5)
        time.sleep(0.05)
        payload = job.as_dict()
        self.assertEqual(payload["step"], "transcribing")
        self.assertIsNotNone(payload["remaining"])
        self.assertFalse(payload["done"])

    def test_an_error_never_reaches_the_page_as_a_traceback(self):
        manager = ui.JobManager(work_root=self.folder.name)
        with mock.patch.object(manager, "_chain", side_effect=RuntimeError("boom")):
            source = os.path.join(self.folder.name, "x.srt")
            with open(source, "w", encoding="utf-8") as handle:
                handle.write("1\n00:00:00,000 --> 00:00:01,000\nمرحبا\n")
            job = self._wait(manager.create("x.srt", source, target=""))
        self.assertIn("boom", job.error)
        self.assertNotIn("Traceback", job.error)
        self.assertTrue(job.done)

    def test_the_arabic_page_is_right_to_left_and_in_arabic(self):
        arabic = ui.render_page("ar")
        self.assertIn('dir="rtl"', arabic)
        self.assertIn('lang="ar"', arabic)
        self.assertIn("أفلت فيديو أو ملف ترجمة هنا", arabic)
        self.assertIn("ابدأ", arabic)
        english = ui.render_page("en")
        self.assertIn('dir="ltr"', english)
        self.assertIn("Drop a video or a subtitle file here", english)
        self.assertNotIn("أفلت فيديو", english)

    def test_every_string_has_both_languages(self):
        for key, pair in ui.STRINGS.items():
            self.assertEqual(len(pair), 2, key)
            self.assertTrue(pair[0].strip(), key)
            self.assertTrue(pair[1].strip(), key)
            if key not in ("title", "switch"):
                self.assertNotEqual(pair[0], pair[1], "%s is not translated" % key)

    def _server(self):
        manager = ui.JobManager(work_root=self.folder.name, runner=lambda job: None)
        httpd, base = _start(manager)
        self.addCleanup(httpd.server_close)
        self.addCleanup(httpd.shutdown)
        return base

    def test_an_arabic_browser_gets_the_arabic_page(self):
        base = self._server()
        request = urllib.request.Request(base + "/", headers={"Accept-Language": "ar-EG,ar;q=0.9"})
        with urllib.request.urlopen(request) as response:
            body = response.read().decode()
        self.assertIn('dir="rtl"', body)
        # the page offers the way back
        self.assertIn("?lang=en", body)

    def test_the_page_can_be_asked_for_in_either_language(self):
        base = self._server()
        with urllib.request.urlopen(base + "/?lang=ar") as response:
            self.assertIn('dir="rtl"', response.read().decode())
        with urllib.request.urlopen(base + "/?lang=en") as response:
            self.assertIn('dir="ltr"', response.read().decode())

    def test_an_arabic_job_reports_its_error_in_arabic(self):
        source = os.path.join(self.folder.name, "notes.txt")
        with open(source, "w", encoding="utf-8") as handle:
            handle.write("hello")
        manager = ui.JobManager(work_root=self.folder.name)
        job = manager.create("notes.txt", source, target="", lang="ar")
        deadline = time.time() + 10
        while time.time() < deadline and not job.done:
            time.sleep(0.02)
        self.assertTrue(job.done)
        self.assertIn("ليس فيديو", job.error)
        self.assertEqual(job.as_dict()["step"], "توقف")

    def test_the_page_says_what_the_first_download_costs_and_what_it_gives(self):
        for lang, size, sentence in (
            ("en", "484 MB", "draft to correct against the audio"),
            ("ar", "484", "مسودة"),
        ):
            page = ui.render_page(lang)
            self.assertIn(size, page)
            self.assertIn(sentence, page)

    def test_the_page_offers_three_models_with_their_sizes_and_no_accuracy_claims(self):
        for lang in ("en", "ar"):
            page = ui.render_page(lang)
            for value in ("small", "medium", "large-v3"):
                self.assertIn('value="%s"' % value, page)
            self.assertIn("484", page)
            self.assertIn("1.5", page)
            self.assertIn("3.1", page)
            # no accuracy claim anywhere on the page: we have not measured the
            # bigger models, so no percentage goes in front of a user
            self.assertNotIn("accuracy", page.lower())
            self.assertNotIn("WER", page)
            for claim in ("38%", "55%", "92%"):
                self.assertNotIn(claim, page)
            self.assertIn("does not fall back silently", page) if lang == "en" else self.assertIn("بصمت", page)

    def test_the_chosen_model_reaches_the_job(self):
        source = os.path.join(self.folder.name, "in.srt")
        with open(source, "w", encoding="utf-8") as handle:
            handle.write("1\n00:00:00,000 --> 00:00:02,000\nمرحبا\n")
        manager = ui.JobManager(work_root=self.folder.name, runner=lambda job: None)
        job = manager.create("in.srt", source, target="", model="medium")
        self.assertEqual(job.model, "medium")


if __name__ == "__main__":
    unittest.main()
