# Changelog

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
- 93 tests, including a render test that compares the measured width of a
  line with what libass actually draws.
