# Contributing

Bug reports and patches are welcome.

## Setting up

```bash
git clone https://github.com/yehiasakr/arabic-captions.git
cd arabic-captions
python3 -m venv .venv
. .venv/bin/activate
pip install -e .
```

You also need `ffmpeg` built with libass, libfribidi and libharfbuzz, and at
least one Arabic font installed (Noto Sans Arabic, Cairo, Almarai, ...).
`satar fonts` lists what fontconfig can see.

## Running the tests

```bash
python -m unittest discover -s tests -t .
```

The tests are standard library `unittest`, so nothing extra to install.
Tests that need a font or ffmpeg skip themselves when those are missing.
The render tests in `tests/test_render.py` are the interesting ones: they
burn a line with ffmpeg and compare the ink on screen with the width satar
measured. If you change measurement, they should still pass.

## What a good change looks like

- A line of Arabic never breaks inside a word, and never starts with `،`,
  `؟` or `.`.
- Widths stay calibrated to libass. If you touch `satar/widths.py`, run the
  render tests and say in the pull request what the measured-to-drawn ratio
  was before and after.
- New behaviour comes with a test, and the test fails before the change.
- `README.md` and `CHANGELOG.md` are updated when the command line changes.

## Reporting a rendering bug

Please include: the text, the font, the frame size, the ffmpeg version
(`ffmpeg -version`), and a screenshot. Arabic rendering problems are almost
always about the font or the libass build, and those three facts pin it down.
