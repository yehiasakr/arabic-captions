# Changelog

## 0.1.2 - 2026-12-16

The calibration test failed on CI with the same number 0.1.0 produced,
0.8010104489608451 for `تقرير BNP Paribas`, while passing locally. Both
things were true, and the reason matters.

When the caption font cannot draw a character, libass substitutes a face of
its own choosing and draws it at a size of its own choosing. satar measured
the substitute it expected and left the rest to libass, so on a machine where
fontconfig handed libass something else the measured width stopped matching
the drawn one. The 0.1.1 fallback chain made the guess better without
removing it, which is why the number did not move by a digit.

Runs that the caption font cannot draw are now named and sized explicitly in
the ASS: `{\fn Noto Sans\fs87.2}` for a Latin word, with `\fn`/`\fs` for
the caption font after it. The drawn run is the file that was measured, at
the size it was measured, so nothing is left for libass to decide. The name
is only used when fontconfig maps that family back to the same file; when it
does not, satar falls back to pinning the size alone.

Verified across six caption fonts, including two that cannot set Arabic at
all: every case now draws between 98.7% and 100.1% of the measured width.
`docs/check_calibration.py` prints that table, and CI runs it as its own
step, so the number is visible in the log instead of hidden inside a test.

Also in this release:

- `tests/test_render.py` calibrates against every caption font it can find
  (Noto Sans Arabic, Noto Naskh, Noto Kufi, DejaVu Sans, DejaVu Serif), not
  just whichever one resolves first. A green run on one machine now means
  something on another.

## 0.1.1 - 2026-12-16

Fixes found by CI and by the first publish.

- A caption font that cannot set Arabic is now refused with a clear message
  instead of being used. Before this, the measurer fell back to `.notdef`
  widths while libass substituted a real Arabic font at a size nothing could
  predict, which put measured widths about 20% short. Found by the render
  calibration test on a machine without Noto Sans Arabic.
- Characters the caption font lacks are now looked up through a chain of
  fallback fonts rather than a single one, so a Latin-only caption font still
  measures Arabic against a font that has it.
- `Measurer(fallback=...)` accepts a face or a list and no longer ignores the
  argument.
- CI: Python 3.10 to 3.13 (3.9 is no longer on the runner image), Arabic
  fonts installed explicitly, and a step that fails if a font which can set
  Arabic does not resolve.
- README: status badge, repository URL, and a short looping GIF of the demo.
- The substitution warning only fires for letters and digits now. Warning
  about a substituted %% on every run with the default font was noise.

## 0.1.0 - 2026-12-16

First release.

- Arabic-aware line breaking: measured widths, no mid-word breaks, closing
  punctuation kept off the start of a line, minimum-raggedness wrapping so
  the lines are balanced.
- Exact width measurement through Pillow + Raqm, sized to match libass
  (`Fontsize` scaled by the font's ascender-to-descender box, not by its em).
- Substituted glyphs (Latin, `%`, `?` in a font without them) are pinned to
  the caption's size with `\fs`, so mixed Arabic/Latin lines do not come out
  with two sizes.
- ASS writer with `WrapStyle: 2`, correct PlayRes, and brace escaping.
- SRT and VTT parsing; long cues are split into consecutive cues with
  proportional timing.
- Plain text input is split into sentences, grouped into captions that fit,
  and spread across the video's duration.
- Frame presets for 1080x1920, 1080x1350, 1080x1080 and 1920x1080, scaled to
  any other frame size.
- `satar burn` calls ffmpeg with the right filter, escaping and font
  directory.
- Tests, including a render test that compares the measured width of a
  line with what libass actually draws.
