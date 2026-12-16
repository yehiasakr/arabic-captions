"""Width measurement: exact when Pillow is there, honest when it is not."""

import unittest

from satar.widths import Measurer, estimate_em, estimate_width, have_exact_backend

from .helpers import (
    estimate_measurer,
    estimate_measurer_for,
    exact_measurer,
    system_face,
    synthetic_face,
)

MIXED = "الاقتصاد المصري 12.5% في 2026 — تقرير BNP Paribas"


class EstimateTests(unittest.TestCase):
    def test_diacritics_take_no_width(self):
        self.assertEqual(estimate_em("\u064e"), 0.0)
        self.assertAlmostEqual(estimate_width("بَ", 100), estimate_width("ب", 100))

    def test_digits_are_about_half_an_em(self):
        self.assertGreater(estimate_em("5"), 0.4)
        self.assertLess(estimate_em("5"), 0.7)

    def test_width_scales_with_size(self):
        self.assertAlmostEqual(estimate_width("نص", 50) * 2, estimate_width("نص", 100))

    def test_empty_string(self):
        self.assertEqual(estimate_width("", 64), 0.0)


class ExactTests(unittest.TestCase):
    def test_exact_and_estimated_agree_within_tolerance(self):
        exact = exact_measurer(64)
        estimate = estimate_measurer_for(exact.face, 64)
        difference = abs(exact.width(MIXED) - estimate.width(MIXED)) / exact.width(MIXED)
        self.assertLess(difference, 0.30, "estimate is %.0f%% off" % (difference * 100))

    def test_a_mixed_line_measures_wider_than_its_arabic_part(self):
        measurer = exact_measurer(64)
        self.assertGreater(measurer.width(MIXED), measurer.width("الاقتصاد المصري في"))

    def test_space_is_positive(self):
        measurer = exact_measurer(64)
        self.assertGreater(measurer.width(" "), 0)

    def test_ass_font_size_is_bigger_than_em_px_for_tall_fonts(self):
        measurer = exact_measurer(64)
        if measurer.face.scale < 1:
            self.assertGreater(measurer.ass_font_size, 64)
        else:
            self.assertLessEqual(measurer.ass_font_size, 64)


class BackendTests(unittest.TestCase):
    def test_estimate_backend_needs_no_font_file(self):
        measurer = Measurer(synthetic_face(), 64, backend="estimate")
        self.assertGreater(measurer.width("نص عربي"), 0)

    def test_unknown_backend_is_rejected(self):
        with self.assertRaises(ValueError):
            Measurer(synthetic_face(), 64, backend="magic")

    def test_pil_backend_without_raqm_is_refused(self):
        if have_exact_backend():
            self.skipTest("Raqm is available here")
        with self.assertRaises(ValueError):
            Measurer(synthetic_face(), 64, backend="pil")

    def test_describe_reports_the_numbers(self):
        measurer = estimate_measurer(64)
        described = measurer.describe()
        self.assertEqual(described["em_px"], 64.0)
        self.assertEqual(described["backend"], "estimate")
        self.assertIn("ass_font_size", described)


if __name__ == "__main__":
    unittest.main()
