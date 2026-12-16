# Changelog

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
