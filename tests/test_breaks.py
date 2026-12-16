"""Line breaking: the rules that matter for Arabic."""

import unittest

from sutur.breaks import NO_LINE_START, has_rtl, normalize, tokenize, wrap, wrap_report
from sutur.widths import Measurer

from .helpers import estimate_measurer, exact_measurer

SENTENCE = (
    "الحرب غيّرت الاقتصاد المصري: 12.5% من عائدات قناة السويس اختفت في 90 يومًا، "
    "وتقارير BNP Paribas تتوقع تعافيًا في 2026."
)


class TokenizerTests(unittest.TestCase):
    def test_closing_punctuation_is_glued_to_the_word_before_it(self):
        tokens = tokenize("قال لي : نعم ، ثم خرج .")
        for token in tokens:
            self.assertNotIn(token[0], NO_LINE_START, "token starts with punctuation: %r" % token)
        self.assertEqual(" ".join(tokens), "قال لي : نعم ، ثم خرج .")

    def test_opening_quote_stays_with_the_word_after_it(self):
        tokens = tokenize('قال «الاقتصاد» ثم "ذهب"')
        self.assertIn("«الاقتصاد»", tokens)

    def test_percent_sign_never_stands_alone(self):
        tokens = tokenize("ارتفع 12.5 % فقط")
        self.assertIn("12.5 %", tokens)

    def test_normalize_collapses_runs_of_spaces(self):
        self.assertEqual(normalize("  نص    فيه   فراغات  "), "نص فيه فراغات")

    def test_empty_text_has_no_tokens(self):
        self.assertEqual(tokenize("   "), [])


class WrapTests(unittest.TestCase):
    def setUp(self):
        self.measurer = estimate_measurer(64)
        self.max_width = 848.0

    def test_no_line_exceeds_the_frame(self):
        lines = wrap(SENTENCE, self.measurer, self.max_width)
        self.assertGreater(len(lines), 1)
        for line in lines:
            self.assertLessEqual(self.measurer.width(line), self.max_width + 0.5, line)

    def test_words_are_never_cut(self):
        lines = wrap(SENTENCE, self.measurer, self.max_width)
        rebuilt = " ".join(lines)
        self.assertEqual(rebuilt, normalize(SENTENCE))

    def test_no_line_starts_with_closing_punctuation(self):
        text = "قال إن الأسعار ارتفعت، ثم عاد، ثم صمت؛ وسأل: إلى متى؟"
        for line in wrap(text, self.measurer, 400):
            self.assertNotIn(line[0], NO_LINE_START, "line starts with punctuation: %r" % line)

    def test_numbers_and_latin_words_are_measured_not_counted(self):
        # "BNP Paribas" is 11 characters but narrow; a character-count wrap
        # would put far fewer words on the line.
        text = "تقارير BNP Paribas تتوقع تعافيًا في الربع الثالث من 2026"
        lines = wrap(text, self.measurer, 700)
        self.assertIn("BNP Paribas", " ".join(lines))
        self.assertTrue(any("BNP" in line for line in lines))
        for line in lines:
            self.assertLessEqual(self.measurer.width(line), 700.5)

    def test_two_line_wrap_is_balanced(self):
        text = "الاقتصاد المصري تعافى قليلًا في الربع الثالث لكن الشحن لم يعد بعد"
        lines = wrap(text, self.measurer, 820)
        self.assertEqual(len(lines), 2)
        first, second = (self.measurer.width(line) for line in lines)
        self.assertGreater(min(first, second) / max(first, second), 0.55)

    def test_a_word_wider_than_the_frame_is_broken_and_reported(self):
        word = "الاستثمارات" * 4
        result = wrap_report(word, self.measurer, 120)
        self.assertGreater(len(result.lines), 1)
        self.assertTrue(result.broken_words)
        self.assertTrue(result.notes)
        for line in result.lines:
            self.assertLessEqual(self.measurer.width(line), 120.5)

    def test_hard_line_breaks_are_kept(self):
        lines = wrap("السطر الأول\nالسطر الثاني", self.measurer, 848)
        self.assertEqual(lines, ["السطر الأول", "السطر الثاني"])

    def test_empty_input(self):
        self.assertEqual(wrap("", self.measurer, 848), [])
        self.assertEqual(wrap("   \n  ", self.measurer, 848), [])

    def test_zero_width_is_rejected(self):
        with self.assertRaises(ValueError):
            wrap("نص", self.measurer, 0)


class ExactMeasurementTests(unittest.TestCase):
    """The same rules, but with a real font file behind the widths."""

    def test_lines_fit_with_exact_widths(self):
        measurer = exact_measurer(64)
        lines = wrap(SENTENCE, measurer, 848)
        for line in lines:
            self.assertLessEqual(measurer.width(line), 848.5, line)

    def test_joined_arabic_is_narrower_than_isolated_letters(self):
        measurer = exact_measurer(64)
        word = "الاقتصاد"
        joined = measurer.width(word)
        separate = sum(measurer.width(letter) for letter in word)
        self.assertLess(joined, separate * 0.85)



class LatinPhraseTests(unittest.TestCase):
    """A Latin name stays in one piece, and a line with Arabic is Arabic."""

    def _measurer(self):
        """Whichever backend this machine has, exact or estimated.

        The property under test is in the tokenizer, not in the widths, so it
        has to hold on the estimate backend too: that is the path someone
        without a Pillow wheel gets, and CI installs the package with
        --no-deps on purpose to prove it stands on its own.
        """
        from .helpers import covering_face

        face = covering_face("تقارير BNP Paribas تتوقع تعافيًا في الربع الثالث من 2026، بشرط عودة الشحن.")
        if face is None:
            self.skipTest("no font covers the line")
        from sutur.widths import Measurer, have_exact_backend

        return Measurer(face, 64, backend="pil" if have_exact_backend() else "estimate")

    def test_a_latin_name_is_not_split_across_lines(self):
        text = "تقارير BNP Paribas تتوقع تعافيًا في الربع الثالث من 2026، بشرط عودة الشحن."
        lines = wrap(text, self._measurer(), 848)
        self.assertGreater(len(lines), 1)
        joined = " ".join(lines)
        self.assertIn("BNP Paribas", joined)
        for line in lines:
            self.assertNotEqual(line.strip(), "BNP")
            self.assertFalse(line.startswith("Paribas"), "the name was split: %r" % line)

    def test_a_line_that_opens_with_a_latin_word_is_still_an_arabic_line(self):
        self.assertTrue(has_rtl("Paribas تتوقع تعافيًا"))
        self.assertFalse(has_rtl("BNP Paribas"))
        self.assertTrue(has_rtl("12.5% من عائدات"))


if __name__ == "__main__":
    unittest.main()