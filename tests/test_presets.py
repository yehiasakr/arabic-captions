"""Frame presets and how they follow a different frame size."""

import unittest

from sutur.presets import PRESETS, get_preset, preset_for_size


class PresetTests(unittest.TestCase):
    def test_the_four_shapes_are_there(self):
        sizes = {(p.width, p.height) for p in PRESETS.values()}
        self.assertEqual(
            sizes, {(1080, 1920), (1080, 1350), (1080, 1080), (1920, 1080)}
        )

    def test_safe_area_is_inside_the_frame(self):
        for preset in PRESETS.values():
            self.assertGreater(preset.max_text_width, preset.width * 0.5)
            self.assertLess(preset.margin_bottom, preset.height * 0.4)
            self.assertLess(preset.margin_top, preset.height * 0.3)

    def test_scaling_keeps_proportions(self):
        reels = get_preset("reels")
        small = reels.scaled_to(720, 1280)
        self.assertAlmostEqual(small.margin_bottom / 1280, reels.margin_bottom / 1920, places=2)
        self.assertAlmostEqual(small.em_px / 720, reels.em_px / 1080, places=2)
        self.assertEqual(small.max_lines, reels.max_lines)

    def test_aliases(self):
        self.assertEqual(get_preset("tiktok").name, "reels")
        self.assertEqual(get_preset("youtube").name, "wide")
        self.assertEqual(get_preset("IG").name, "feed")

    def test_unknown_preset_lists_the_options(self):
        with self.assertRaises(KeyError) as caught:
            get_preset("cinema")
        self.assertIn("reels", str(caught.exception))

    def test_preset_for_size_picks_the_closest_shape(self):
        self.assertEqual(preset_for_size(1080, 1920).name, "reels")
        self.assertEqual(preset_for_size(1920, 1080).name, "wide")
        self.assertEqual(preset_for_size(720, 720).name, "square@720x720")
        self.assertEqual(preset_for_size(1080, 1350).name, "feed")

    def test_oversized_font_is_clamped_by_the_frame(self):
        preset = get_preset("reels").scaled_to(200, 356)
        self.assertGreater(preset.em_px, 0)
        self.assertGreater(preset.margin_left, 0)


if __name__ == "__main__":
    unittest.main()
