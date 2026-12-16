"""The CTranslate2 engine: sentence splitting, package lookup, the path through English."""

import json
import os
import tempfile
import unittest
from unittest import mock

from sutur import ct2


class SentenceTests(unittest.TestCase):
    def test_sentences_break_at_the_punctuation_that_ends_them(self):
        text = "الأولى. الثانية! الثالثة؟ الرابعة"
        self.assertEqual(
            ct2.split_sentences(text), ["الأولى.", "الثانية!", "الثالثة؟", "الرابعة"]
        )

    def test_a_single_sentence_stays_whole(self):
        self.assertEqual(ct2.split_sentences("بلا نقطة"), ["بلا نقطة"])

    def test_empty_text_gives_nothing(self):
        self.assertEqual(ct2.split_sentences("   "), [])


class PackageTests(unittest.TestCase):
    def setUp(self):
        self._folder = tempfile.TemporaryDirectory()
        self.addCleanup(self._folder.cleanup)
        self._env = mock.patch.dict(os.environ, {"XDG_DATA_HOME": self._folder.name})
        self._env.start()
        self.addCleanup(self._env.stop)

    def test_the_data_dir_follows_xdg(self):
        self.assertEqual(
            ct2.data_dir(), os.path.join(self._folder.name, "sutur", "models")
        )

    def test_installed_pairs_reads_the_metadata(self):
        path = ct2.package_dir("ar", "en")
        os.makedirs(path)
        with open(os.path.join(path, "metadata.json"), "w", encoding="utf-8") as handle:
            json.dump({"from_code": "ar", "to_code": "en"}, handle)
        self.assertIn(("ar", "en"), ct2.installed_pairs())

    def test_a_folder_without_metadata_is_not_a_package(self):
        os.makedirs(ct2.package_dir("xx", "yy"))
        self.assertEqual(ct2.installed_pairs(), set())

    def test_no_download_says_which_package_is_missing(self):
        with self.assertRaises(ct2.EngineError) as caught:
            ct2.ensure_pair("ar", "de", allow_download=False)
        self.assertIn("no ar to de package is installed", str(caught.exception))


class TranslateTests(unittest.TestCase):
    def test_sentences_are_translated_one_at_a_time(self):
        seen = []

        def fake(text, source, target):
            seen.append(text)
            return text.upper()

        with mock.patch.object(ct2, "installed_pairs", return_value={("ar", "en")}), \
             mock.patch.object(ct2, "_direct", side_effect=fake):
            out = ct2.translate_text("أولى. ثانية.", "ar", "en")
        self.assertEqual(seen, ["أولى.", "ثانية."])
        self.assertEqual(out, "أولى. ثانية.".upper())

    def test_without_a_direct_package_it_goes_through_english(self):
        calls = []

        def fake(text, source, target):
            calls.append((source, target))
            return text

        with mock.patch.object(ct2, "installed_pairs", return_value={("ar", "en"), ("en", "fr")}), \
             mock.patch.object(ct2, "_direct", side_effect=fake):
            ct2.translate_text("مرحبا", "ar", "fr")
        self.assertEqual(calls, [("ar", "en"), ("en", "fr")])

    def test_same_language_is_a_no_op(self):
        self.assertEqual(ct2.translate_text("مرحبا", "ar", "ar"), "مرحبا")


if __name__ == "__main__":
    unittest.main()
