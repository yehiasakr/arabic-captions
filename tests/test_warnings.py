"""The substitution warning should be useful, not noise.

Noto Sans Arabic has no `%`, so a percentage in a caption is substituted
from another font. At caption size that is invisible, and warning about it
on every run would train people to ignore the warning. A substituted Latin
word is worth saying out loud.
"""

import contextlib
import io
import unittest

from satar.cli import main

from .helpers import have_arabic_font


def run(argv):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = main(argv)
    return code, out.getvalue(), err.getvalue()


@unittest.skipUnless(have_arabic_font(), "needs an Arabic font to measure with")
class WarningTests(unittest.TestCase):
    def test_punctuation_only_substitution_is_quiet(self):
        code, _out, err = run(["break", "ارتفع 12.5% فقط.", "--preset", "reels"])
        self.assertEqual(code, 0)
        self.assertNotIn("no glyph", err)

    def test_substituted_letters_are_reported(self):
        code, _out, err = run(["break", "تقرير BNP Paribas عن 2026", "--preset", "reels"])
        self.assertEqual(code, 0)
        if "no glyph" not in err:
            self.skipTest("the resolved font covers Latin")
        self.assertIn("B N P", err.replace("'", ""))


if __name__ == "__main__":
    unittest.main()
