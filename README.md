# satar · سطر

**Arabic captions that fit.**

[![ci](https://github.com/yehiasakr/arabic-captions/actions/workflows/ci.yml/badge.svg)](https://github.com/yehiasakr/arabic-captions/actions/workflows/ci.yml)

`satar` (سطر, "line") breaks Arabic text into lines that actually fit the
frame, writes an ASS subtitle file that ffmpeg can shape and burn, and runs
the burn for you. One command takes a text file and a video to a captioned
video, with the Arabic joined, right to left, and inside the safe area.

```bash
satar burn clip.mp4 -o captioned.mp4 --text script.txt --preset reels
```

Three things it handles that a plain character count does not:

- **Breaks on words, by width.** Every line is measured with the real font at
  the size it will be drawn, so `12.5%` and `BNP Paribas` take the room they
  take, not the room their letter count suggests. Arabic letters join, so a
  word is roughly half as wide as the same letters drawn separately; counting
  characters gets this wrong twice.
- **Keeps the safe area.** Presets for the four frames that matter
  (1080x1920, 1080x1350, 1080x1080, 1920x1080) with margins that clear the
  platform's own interface, scaled to any other frame size.
- **Writes ASS that renders.** `WrapStyle: 2` so libass keeps our breaks,
  logical-order text so fribidi and HarfBuzz do the bidi and the shaping, and
  braces escaped. No pre-shaping, no reversing strings by hand.

| The usual recipe: `textwrap` on a character count | With `satar` |
|---|---|
| ![before](docs/before-small.png) | ![after](docs/after-small.png) |
| Runs off both edges, and the `%` is drawn twice the size of the digits around it. | Inside the safe area, one size for the whole line. |

![a 3.5 second loop of the demo clip](docs/demo.gif)

The loop above is `docs/demo.mp4`, fifteen seconds at 1080x1920 burned with
`satar burn` from [`examples/demo.txt`](examples/demo.txt). The subtitle file
it used is [`docs/demo.ass`](docs/demo.ass), and
[`docs/make_assets.sh`](docs/make_assets.sh) regenerates all of it.

The pictures and the loop are set in IBM Plex Sans Arabic, which is not
installed by default. It is free from Google Fonts
(`fonts.google.com/specimen/IBM+Plex+Sans+Arabic`); install it, or any of
Cairo, Almarai or Tajawal, and satar picks it up. With none of them, satar
falls back to Noto Sans Arabic and a borrowed glyph for the `%` is drawn at a
size libass chooses, which is what the "before" picture shows.

## Install

Not on PyPI yet. From the repository:

```bash
git clone https://github.com/yehiasakr/arabic-captions.git
cd arabic-captions
pip install -e .
```

or straight from git:

```bash
pip install git+https://github.com/yehiasakr/arabic-captions.git
```

Requirements:

- Python 3.10 or newer.
- Pillow (`pip` brings it in). It needs the Raqm layout engine, which every
  recent Pillow wheel includes; without it satar falls back to estimated
  widths and says so.
- `ffmpeg` with `libass`, `libfribidi` and `libharfbuzz` for burning. Any
  distro build has them; `ffmpeg -version | head -1` shows the configuration.
- An Arabic font. `satar fonts` lists what fontconfig can see. Noto Sans
  Arabic, Cairo, Almarai and IBM Plex Sans Arabic all work.

## Three worked examples

### 1. A text file and a vertical video

```bash
satar burn clip.mp4 -o captioned.mp4 --text script.txt --preset reels
```

```
captioned.mp4: 5 captions burned, 1080x1920
subtitle file kept at captioned.ass
```

The text is split into sentences, grouped into captions that fit three lines,
and spread across the video's duration in proportion to how much each one
says. The generated `.ass` is kept next to the output so you can look at it,
edit it, or burn it again without redoing the work.

Before and after, same text, same font, same frame: see the two pictures
above. The "before" one is `docs/naive_wrap.py`, which wraps on 40 characters
the way most people start out.

### 2. An SRT that already exists

```bash
satar build subtitles.srt -o captions.ass --preset feed
satar burn clip.mp4 -o captioned.mp4 --ass captions.ass
```

Timings are kept; the line breaks are redone for a 1080x1350 frame. A cue
whose text needs more than three lines is split into consecutive cues
with the time divided by how much text each one carries, instead of showing
four lines at once. Inline `<i>` and `{\an8}` markup from the source file is
dropped rather than printed.

A cue satar cannot read stops the run instead of disappearing: a timestamp it
cannot parse, a minute or second field past 59, or an end before its start
exits 2 and names the cue and the line, for SRT and VTT alike. 0.1.6 skipped
the block and exited 0, which put the loss somewhere nobody looks.

### 3. Just the lines, in Python

```python
from satar import Measurer, wrap

measurer = Measurer.from_family("Noto Sans Arabic", em_px=64)
for line in wrap("في الشهر الأول من الحرب، فقد الاقتصاد المصري 12.5% من عائدات قناة السويس.",
                 measurer, max_width=848):
    print(f"{measurer.width(line):6.0f}  {line}")
```

```
   738  في الشهر الأول من الحرب،
   794  فقد الاقتصاد المصري 12.5%
   710  من عائدات قناة السويس.
```

Or from the shell:

```bash
satar break "في الشهر الأول من الحرب، فقد الاقتصاد المصري 12.5% من عائدات قناة السويس." --preset reels
```

## Frame presets

| preset | frame | margins L / R / T / B | text | lines |
|---|---|---|---|---|
| `reels` | 1080x1920 | 84 / 148 / 200 / 380 | 64 px | 3 |
| `feed` | 1080x1350 | 72 / 72 / 140 / 220 | 56 px | 3 |
| `square` | 1080x1080 | 72 / 72 / 120 / 150 | 54 px | 2 |
| `wide` | 1920x1080 | 120 / 120 / 60 / 96 | 52 px | 2 |

The text size is the size on screen: 64 px means the font's em square is 64
pixels tall, whatever font you pick. satar converts that to the ASS
`Fontsize` the font actually needs (see below).

The margins clear the interface these platforms draw over the picture: the
caption bar and buttons at the bottom of Reels and TikTok, the action rail on
the right (which is why the right margin on `reels` is wider than the left),
the progress bar on a YouTube player. They are pragmatic defaults, not
published platform specs, and every one can be overridden with
`--margin-bottom`, `--margin-left`, `--margin-right`, `--font-size` or
`--max-lines`.

Any other frame size works too: `--size 720x1280` with `--preset reels` lays
the captions out for that frame, margins and text scaled to match. On `burn`
the video is scaled to `--size` as well.

## Command line

```
satar burn VIDEO -o OUT.mp4 (--text FILE | --subs FILE | --ass FILE) [options]
satar build INPUT -o OUT.ass [--duration SECONDS] [options]
satar break TEXT [--file FILE] [options]
satar presets
satar fonts
```

`burn` reads the video's real frame size and lays the captions out for it.
Pass `--size 1080x1920` to scale the video to that size as well.

Useful flags on `burn`:

- `--dry-run` prints the ffmpeg command and runs nothing.
- `--crf` (default 20) and `--speed` (default `medium`) go straight to x264.
- `--no-audio` drops the audio track.
- `--ass-out PATH` chooses where the generated subtitle file goes.

Frame and style flags, on `break`, `build` and `burn`:

| flag | what it does |
|---|---|
| `-p, --preset` | `reels`, `feed`, `square`, `wide` (aliases: `tiktok`, `shorts`, `instagram`, `youtube`, `vertical`, `landscape`) |
| `-s, --size` | frame size, `1080x1920` |
| `--font-size` | text size in pixels, as drawn |
| `--max-lines` | most lines one caption may use |
| `--align` | `bottom-center` (default), `bottom-right`, `top-center`, ... |
| `-f, --font` | font family name |
| `--font-file` | a `.ttf`/`.otf` path instead of a family name |
| `--color`, `--outline-color`, `--outline`, `--shadow` | look of the text |
| `--backend` | `auto` (default), `pil` (exact), `estimate` |
| `--fallback-size` | `match` (default) or `raw`, see below |
| `--json` | machine-readable output |

## How it works

### Widths are measured the way libass draws them

The one thing that has to be right is the width of a line. It is measured
with Pillow's Raqm engine, which runs HarfBuzz, so joined letters, lam-alef
ligatures and bidi runs are measured as they are drawn.

The number that goes into the ASS file is not that size, though. libass does
not treat `Fontsize` as an em size: it scales each face so that the font's own
ascender-to-descender box equals `Fontsize`. Noto Sans Arabic's box is 2112
units against a 1000-unit em, so glyphs are drawn at 0.47 of the number you
write:

```
Fontsize: 135  ->  em drawn at 135 x (1000 / 2112) = 64 px
```

Measure a line at 135 px instead of 64 and every line comes out about twice
as wide as it really is, so the wrapper puts half as many words on it as it
should. satar reads `head` and `hhea` out of the font file and does that
division, which is why `--font-size 64` gives 64 pixels with any font. The
render tests check this against ffmpeg's own output.

### The direction is stated in the text, and one font draws the line

libass decides the paragraph direction of a line from what the line starts
with. A caption that opens with a number or a Latin word was laid out left to
right, so `12.5% من عائدات` came out with the number at the far end of the
line and the words in the wrong order. satar wraps every line that carries
Arabic in U+202B and U+202C, which states the direction where the text is
read:

```
‫12.5% من عائدات قناة السويس.‬
```

Zero width, so nothing measured changes, and a line with no Arabic is left
alone.

The second half is the font. Noto Sans Arabic has no Latin letters and no `%`,
so libass borrows those glyphs from another face and sizes that face by its
own metrics: a `%` inside an Arabic caption comes out bigger than the digits
beside it. That is the oversized `%` in the "before" picture.

satar picks the font by scoring the whole file, not one line at a time: every
installed face drawn for Arabic is scored on how many of the file's own
characters it has no glyph for, and the lowest score wins. Ties go to the
earlier family, so Cairo, Almarai, IBM Plex Sans Arabic and Tajawal come
before the Noto Arabic families. A general face that happens to carry Arabic
(DejaVu, Liberation) is only considered when no Arabic-designed face is
installed at all: it draws the whole line at one size, but it sets the Arabic
like an afterthought, and the Arabic is the caption.

Scoring the file is what stops one line from deciding the font for all of
them. 0.1.6 asked whether a face covered *every* character, so a single emoji
sent a 320-cue file from IBM Plex Sans Arabic to Noto Sans Arabic, which has no
Latin - and every Latin run in the file, URLs included, was then a borrowed
glyph at roughly twice the caption size. One emoji now costs one borrowed
glyph on the one line that carries it, and the warning names that cue:

```
satar: cue 17 at 0:01:00.00 borrows 1 character(s) from another font: '😀'
satar: IBM Plex Sans Arabic has no glyph for those characters, so they are
drawn from another face at a size satar does not control: 1 of 17 cue(s)
carry at least one.
```

`--json` carries the same list under `borrowed`, one entry per cue.

Pinning the borrowed run with `\fn` and `\fs` (`--fallback-size match`) makes
the size exact, and on the libass builds tested here it also lays the line out
backwards, which is why it is opt-in and off by default.

`python3 docs/check_order.py --text "12.5% من عائدات"` prints where each word
of a line lands.

### Breaking

- Words are measured once, then a minimum-raggedness search picks the break
  points for the whole block, so a two-line caption comes out 55/45 rather
  than full-then-orphan.
- Closing punctuation (`،` `؛` `؟` `.` `!` `%` `»`) is glued to the word
  before it and opening marks (`«` `(` `"`) to the word after, so a line can
  never begin with `،` or end with `«`.
- A single word wider than the frame is split at character level as a last
  resort, and the CLI tells you it happened.
- Text goes into the ASS file in logical order, one `\N` per line.
  `WrapStyle: 2` stops libass from re-wrapping it.

### Timing

An SRT or VTT keeps its timings. Plain text is split on sentence ends
(`.` `!` `?` `؟`), grouped into captions that fit, and given a share of the
duration proportional to its length, with a floor of 0.9 s per caption so a
short one is not flashed on screen.

## Python

```python
from satar import AssDocument, Measurer, Style, build_events, text_to_cues

measurer = Measurer.from_family("Noto Sans Arabic", em_px=64)
cues = text_to_cues(script, duration=30, measurer=measurer,
                    max_width=848, max_lines=3)
events = build_events(cues, measurer, max_width=848, max_lines=3)

doc = AssDocument(
    width=1080, height=1920,
    style=Style(font_name=measurer.face.family, font_size=measurer.ass_font_size,
                margin_l=84, margin_r=148, margin_v=380),
)
for start, end, lines in events:
    doc.add_lines(start, end, lines, formatter=measurer.ass_text)
doc.write("captions.ass")
```

The pieces are usable on their own: `satar.fonts.load_face`,
`satar.widths.Measurer`, `satar.breaks.wrap`, `satar.ass.AssDocument`,
`satar.subtitles.parse_subtitles`.

## Known limits

- One style for the whole file. No karaoke, no word-by-word highlighting, no
  per-cue colours.
- Timing for plain text is proportional to text length, not detected from
  speech. If the narration pauses, the captions will not follow it. Use an
  SRT from a transcription tool when that matters.
- Each word is measured on its own and the line is the sum plus the spaces.
  Arabic does not kern across a space, so the error is well under 1%, but a
  tight Latin line could drift slightly from the sum of its words.
- Without Pillow or Raqm the widths come from a table of per-character
  averages, about ±15% on Arabic. The CLI says so when it happens.
- Font sizes are derived from `hhea`. A font whose OS/2 metrics differ
  sharply from `hhea` could be a few percent off. The render test would catch
  it for that font, not for yours; `satar burn --dry-run` plus a single frame
  is the quick way to check a new font.
- The `\fs` fix assumes the current libass behaviour for substituted glyphs.
  `--fallback-size raw` turns it off if a future version changes.
- Inline markup in SRT/VTT (`<i>`, `<b>`, `{\an8}`) is dropped, not carried
  over.
- Tuned for Arabic. Hebrew would break sensibly but the presets and the
  defaults are sized for Arabic script.
- A font that covers the most characters of the file is preferred over
  substitution, so the common case is one font and one size. When nothing
  installed covers a character, the borrowed glyph is drawn at libass's size,
  which can be larger than the caption, and satar warns per cue and says how
  many cues carry one. `--fallback-size match` pins the size instead, at the
  cost of a split line that some libass builds lay out backwards.
- A font with no Arabic in it is refused rather than used. libass would
  quietly substitute another font for every letter and draw it at a size
  nothing here can predict, so `satar` stops and says so.
- No fontconfig on the machine (a bare Windows install, for example) means
  `--font-file path/to/font.ttf` rather than a family name.

## Tests

```bash
python -m unittest discover -s tests -t .
python docs/check_calibration.py     # measured vs drawn, per font
```

Standard library `unittest`, no test dependencies. Tests that need a font or
ffmpeg skip themselves when those are missing. The ones that matter most are
in `tests/test_render.py`: they burn a line with ffmpeg and compare the ink
on screen with the width satar measured, which is the check that keeps
line breaking honest.

CI runs the suite on Python 3.10 to 3.13 with ffmpeg and Noto fonts installed,
plus a job with no Pillow at all to keep the estimated path working. Before the
tests run it checks that a font which can actually set Arabic resolves, because
a Latin-only font would make the calibration numbers meaningless.

## Licence

MIT. See [LICENSE](LICENSE).

Yehia Sakr, 2026.
