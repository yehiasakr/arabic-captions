# Changelog

## 2.4.2 - 2026-12-16

- The page lets you choose the speech model: `small` (default, 484 MB download),
  `medium` (about 1.5 GB, wants several GB of memory) and `large-v3` (about
  3.1 GB, wants more). The labels carry sizes, not accuracy claims, because the
  bigger models have not been measured on anything here. A line under the
  choice says bigger is slower and needs more memory, and that a machine
  without that memory fails with a message rather than falling back on its own.
- A model that cannot fit in memory now fails with a sentence instead of a
  traceback or a silent kill: "the medium model needs more memory than this
  computer has, so it could not be loaded. Try the smaller small model (about
  484 MB): sutur transcribe FILE -o OUT.srt --model small". That is the failure
  we hit ourselves on a 2 GB machine, so a user will hit it too.

## 2.4.1 - 2026-12-16

**The default model is now `small`, not `base`.** Base is fast and downloads in
145 MB, and on real Arabic audio it produces confident nonsense: measured at
100% and 92% word error on two clean recordings with published text, against
38% and 55% for `small`. A slow draft beats a fast wrong transcript. `base` is
still there for anyone who wants the speed and knows the cost. The fallback now
goes from `small` up to `medium` when `small` itself hears nothing, and both the
page and the README say what the first download costs (484 MB) before the run
rather than after it.

One plain sentence, here and in the README and on the page: **what this gives a
journalist is a draft to correct against the audio, not a finished transcript.**

Pictures and a measurement, otherwise no behaviour change.

- The README shows the page, Arabic and English, from screenshots under `docs/`
  taken from the running interface in Chrome, and the tarball carries them too.
- The README now states how accurate the transcription actually is on real
  Arabic audio, with numbers: two Quran recitations from Wikimedia Commons with
  published text, word error rate 100% and 92% with `base`, 38% and 55% with
  `small`. `base` is not usable on real Arabic audio; `small` is a draft. The
  clean studio example in the section above is a text to speech voice, and that
  is the case where `base` is nearly perfect.

## 2.4.0 - 2026-12-16

**A page instead of a command.** `pip install "sutur[ui]"` and `sutur ui`
starts a local server and opens a page where a video or a subtitle file can be
dragged in, a target language chosen, and the subtitles and the Word file
downloaded when it finishes. Same chain, same defaults, same functions the
command line uses.

- One page, no setup steps: drop a file, pick a language, press start.
- Progress says which step it is on, what it is doing, and about how long is
  left.
- Errors are written to be acted on: "notes.txt is not a video or a subtitle
  file. Drop an .mp4, .mov, .mkv, .wav, .mp3, .srt or .vtt." Never a traceback.
- The server listens on 127.0.0.1 only and nothing is uploaded anywhere; with
  the model and language packs on disk it works offline.
- The page is in Arabic and English, chosen from the browser's language and
  switchable on the page, with the Arabic page laid out right to left and its
  errors written in Arabic rather than translated from the English at runtime.
  Every string is one key in `STRINGS` with both languages on the same line, so
  the two pages cannot drift apart.
- The page is standard library, so the UI adds no framework. The `ui` extra is
  the two engines together: 461 MB in a fresh virtual environment, measured.

## 2.3.0 - 2026-12-16

**Translation no longer needs argostranslate, torch or the CUDA libraries.**
The Argos language packages are CTranslate2 models with a sentencepiece model
beside them, so sutur now reads the same package index, downloads the same
files, and runs the same models directly.

Install size, measured: `sutur[translate]` was 5.8 GB in a fresh virtual
environment (torch 1.2 GB of it, plus the CUDA libraries and stanza, which
argostranslate imports unconditionally). It is now about 200 MB, and the
language packages are the same 81 to 159 MB they always were.

Nothing anyone already runs changes: same command, same flags, same `--terms`
glossary, same timing guarantee, same Word file. The only difference is the
package behind `pip install "sutur[translate]"`.

The output is the same model with the same beam, but it is not byte-identical
to 2.2.1 on every sentence, because argostranslate runs stanza's tokenizer and
multi-word-token expansion over the source first, and that changes the tokens
the model sees. Six sentences, before and after:

| source | 2.2.1 (argostranslate) | 2.3.0 (direct) |
|---|---|---|
| ar: the Suez sentence | In the first month of the war, the Egyptian economy lost 12 percent of the Soyce Channel revenues. | same |
| ar: the village sentence | There are only ten houses left in the village, three without roof. | There are only ten houses left in the village, three of them without a roof. |
| ar: the foreign minister sentence | The Foreign Minister said that the negotiations would resume next week in Geneva. | The Minister for Foreign Affairs said that the negotiations would resume next week in Geneva. |
| ar to fr: the village sentence | Il ne reste que dix maisons dans le village, trois sans toit. | Il ne reste que dix maisons dans le village, dont trois sans toit. |
| ar to fr: the Suez sentence | Dans le premier mois de la guerre, l'économie égyptienne a perdu 12 pour cent des revenus du canal Soyce. | same |
| en to ar: the village sentence | القرية كانت هادئة ذلك الصباح والطريق كان فارغاً | القرية كانت هادئة في ذلك الصباح والطريق كان فارغاً |

Two of six identical, four differ by a word or two with the same meaning.
Matching exactly would mean keeping stanza, which is the 5.8 GB this release
removes.

**The default model now falls back on its own.** When `base` finds nothing in a
file that clearly has sound in it, sutur says so in one line, downloads the
`small` model once (about 484 MB), and tries again: first with the detected
language, then with the two next-best guesses if detection itself was unsure,
and without word timestamps, which is the setting that returns nothing on hard
audio. The attempt that produces the most text wins. A person with a real
recording is no longer left holding an empty subtitle file and a flag to
discover. `allow_fallback=False` (and the API) turns it off.

Measured on Abd al-Karim Qasim's 1963 office recording, 30 s: `base` returned
nothing, the fallback downloaded `small` and produced 18 cues, 30 s of Arabic,
in 93 s on one core.

## 2.2.1 - 2026-12-16

**A glossary.** `sutur translate ... --terms names.tsv` takes a plain file of
`source = target` pairs and applies it to every cue, so a name, a place or a
set phrase comes out the way the list says instead of the way the engine
guessed. This is the fix for the weakness 2.2.0 documented: "قناة السويس" came
back as "Soyce Channel", and with `قناة السويس = Suez Canal` in the list the
same sentence gives "In the first month of the war, the Egyptian economy lost
twelve percent of the proceeds of Suez Canal."

The source term is masked out of the sentence before the engine sees it and the
target term written in afterwards, so the engine never gets a chance at it.
Matching is whole-term and case-sensitive: "قناة السويس" is replaced, "قناة" on
its own is not. The timing does not move, and the Word file carries the
corrected line.

- A terms file line without an `=` is an error that names the line, rather than
  being skipped.
- Blank lines and `#` comments are allowed.
- The README says to keep the list to names and set phrases: a long clause
  masked out can pull the grammar with it.

Also in this release: every link and image in the README is absolute, so the
PyPI page renders them, and `examples/demo.txt` is linked from the repository.

## 2.2.0 - 2026-12-16

**Translation.** `sutur translate interview.srt --to en -o interview-en.srt`
translates a subtitle file locally: no account, no key, language packages
downloaded once and nothing sent anywhere afterwards. (In 2.2.0 that engine was
argostranslate; 2.3.0 replaced it with CTranslate2 and the output is the same
model.)

The timing never moves. Each translated cue keeps the original's start and end
to the millisecond; the line is broken again by the same wrapping engine as
every other caption, in the face its own characters need, never squeezed into
the original's line breaks. A translation that needs more lines than the frame
allows keeps every line, and the command reports how many cues that happened
to.

`--docx` now writes the original and the translation side by side, one row per
cue, so a translation can be checked against what was said before it is sent.

Proven here for Arabic into English, French, Spanish and German, and English
into Arabic. The model is weak on proper nouns: "Suez Canal" came back as "Soyce
Channel" in English, French and German and "Canal de la Soya" in Spanish, and
because the French, Spanish and German paths pivot through English the same
mistake reaches all of them. The README shows the actual sentences rather than
a claim.

- The engine is an optional extra (`pip install "sutur[translate]"`), never a
  hard dependency. Without it the command names the install line and exits 5.
- `--no-download` refuses to fetch a language package and says which one is
  missing.

## 2.1.0 - 2026-12-16

**Transcription.** `sutur transcribe video.mp4 -o subs.srt` writes subtitles
from a video or an audio file, with Whisper running locally on the CPU. No
account, no key, no service: the model downloads once (145 MB for the default
`base`, 75 MB for `tiny`, up to 3.1 GB for `large-v3`) and nothing else leaves
the machine. The language is detected unless `--lang` forces one.

Whisper's timings are kept as they come out of the engine; sutur does not
re-spread them. The lines are re-broken by the same engine that wraps every
other caption, so a transcribed Arabic clip gets the Arabic face, its own
right-to-left direction and widths measured as libass draws them. A segment
that needs more lines than the frame allows is cut only at the start of a word
Whisper timed; with no word times to cut on it stays one cue rather than being
given invented timings.

- `--model` picks the Whisper model; `base` is the default because a laptop
  finishes a ten-minute clip with it.
- `--docx` writes the speech as a Word file: a heading with the file name, the
  language and the date, then a table of timecode and line. Written with the
  standard library, so it adds no dependency.
- The engine is an optional extra (`pip install "sutur[transcribe]"`), never a
  hard dependency. Without it the command names the install line and exits 5,
  with no traceback.

Measured on one CPU core with `faster-whisper` 1.2.1 and the Arabic voice
`ar_JO-kareem-medium`: 9.64 s of speech, `base` int8, 2.4 s model load and
1.5 s to transcribe, language `ar` at 0.99. One word in that sentence came
back wrong ("اثني عشر" as "وثنين عشر"), which is the honest picture of a small
model on Arabic numbers.

## 2.0.1 - 2026-12-16

**2.0.0 broke words in half in every caption written in a Latin script, and in
Cyrillic and Greek too.** The tokenizer glued every run of Latin letters into
one token - a 0.1.7 rule that exists so "BNP Paribas" is not split inside an
Arabic caption. In a caption that is itself Latin it made the whole sentence
one unbreakable token, so the oversized-token path cut it in half:
"Die Geschwindigkeitsbegr" / "enzung", "L'économie française a ch" / "angé",
"\"we will not raise taxes thi" / "s year\"". Every word in an English,
French, German, Spanish, Cyrillic or Greek caption could be cut.

Arabic was never affected. The glue rule is exactly what an Arabic caption
needs, and a caption in Arabic took the path it was written for; the tests that
cover it - `tests/test_breaks.py::LatinPhraseTests::
test_a_latin_name_is_not_split_across_lines`, and the Hebrew equivalent in
`tests/test_languages.py` - are unchanged and still hold.

The glue now applies only when the caption's own script is right to left, which
is the case it was written for; everywhere else words break on their spaces.
Alongside it, four smaller things:

- the oversized path rebalances its pieces so no line is left a single
  character, and prefers to break after `/ - . = &`, so a long URL breaks at
  its slashes instead of mid-word;
- `¿` and `¡` joined the characters that may not end a line, so a Spanish
  opener stays with the word it opens;
- the no-break spaces (U+00A0 and the narrow U+202F) are kept instead of being
  collapsed to a plain space, so French keeps the narrow space before
  `! ? : ;` and inside `« »`;
- the line-breaking rules are now per script, and Latin, Cyrillic and Greek
  captions break on spaces like any other script.

English, French, German and Spanish are verified with rendered frames and a
test per rule: compounds and umlauts in German, punctuation, guillemets and the
apostrophe in French, the openers and the eñe in Spanish, URLs and quoted
phrases in English, plus Cyrillic and Greek for the same defect.
`tests/test_languages.py`.

## 2.0.0 - 2026-12-16

The caption engine is generalised: one subtitle file can now hold captions in
several scripts, and each one is set in a face that can draw it, reading the
way its own script reads. Arabic is still the headline, and Arabic input that
asks the face to draw nothing it lacks comes out exactly as 0.1.7 wrote it.

**The direction was the file's, now it is the caption's.** 0.1.x wrapped a
line in U+202B ... U+202C whenever the line carried any Arabic, and left a
line with none alone. That is the right answer for a file in one language and
the wrong one for a file in four: a Hebrew caption, a Persian caption and an
Arabic one all need the same treatment, and a line inside an Arabic caption
that happens to be a Latin name needs the caption's direction, not its own.
The direction now comes from the caption's first strong character, every line
of the caption carries it, and a caption that reads left to right says so with
U+202A ... U+202C, which is what stops a line that opens in Arabic from
flipping under it. A caption that reads right to left is also aligned to the
right when the alignment is left or right, per caption, with an `\an`
override on the event. For pure Arabic input with nothing the face has to
borrow, the ASS file is byte for byte what 0.1.7 wrote, apart from the two
lines that name the tool.

**The font was the file's, now it is the caption's.** The tiered choice 0.1.7
settled for Arabic - faces drawn for the script first, then general faces that
carry it, then whatever fontconfig lists for the language - is now asked of
every script sutur knows, and answered per caption. A Devanagari caption is
set in a Devanagari face, a Hebrew one in a Hebrew face, a Cyrillic one in a
face with Cyrillic in it, and a mixed Arabic and Latin caption stays on one
Arabic-designed face when that face has the Latin, because one face at one
size is the point. The style names the face most captions use; a caption in
another face names its own with `\fn` and `\fs`, sized so every caption comes
out at the same em. `--font` with a face that cannot draw a caption's script
is still refused rather than handed to libass to substitute.

**A borrowed glyph is now pinned to the caption's size by default.** When the
caption face has no glyph for a character - a `%`, a Latin name inside an
Arabic caption - libass draws that run from another face and sizes it by that
face's own metrics, so it comes out visibly larger than the line around it.
That is the defect the library exists to prevent and it was still the default:
0.1.7 made pinning opt-in (`--fallback-size match`) because an early libass
laid a pinned line out backwards. On the build this release was verified on,
ffmpeg 8.1.3 with libass 0.17.5, FriBidi 1.0.8 and HarfBuzz 2.7.4, the
direction marker and the pinning work together and nothing is reordered, so
`match` is the default and `raw` is the way out for a build that does reorder.
The pictures in `docs/` are regenerated with it.

This is the one place where Arabic output moves: a caption the face has to
borrow a glyph for - Noto Sans Arabic has no `%` - is now measured at the size
that glyph is drawn at, so the line breaks change with it. Measured on a
six-cue Arabic SRT: the `%` was 135 ASS units wide in 0.1.7's model and is 87
in this one, which is what libass actually draws, and one caption that used to
split in two now fits on one.

**Scripts without spaces are broken between characters.** Chinese and
Japanese are set that way, so a Han or kana caption is filled to the frame and
cut, with the closing marks that may not open a line pulled down with the
character before them. Thai takes the same path and is reported: its words end
inside a run of characters and only a dictionary or ICU knows where, so 2.0.0
says so on every run and the README says so up front. It is left out rather
than half-supported.

**Renamed from satar to sutur.** The package, the console script, the imports
and the `SUTUR_*` environment variables are `sutur` from this release; 0.1.7
was the last under the old name, and the entries below keep it because that is
what it was called then. The GitHub repository still has to be renamed, which
needs the owner's account: the old URL keeps working through GitHub's redirect
until it is.

Tests for Latin, Cyrillic, Greek, Hebrew, Devanagari, Han, a mixed Arabic and
Latin line, and Thai as the unsupported case, each asserting the direction
chosen and the width libass draws against the width sutur measured.
`docs/soak.py` runs the twenty-burn and twenty-suite soak the release was
signed off on, with the direction and font assertions inside the loop.

Apart from the name, nothing moved: the module layout is the one 0.1.7 had,
the CLI flags are the ones 0.1.7 had, and transcription is still a separate
step.

## 0.1.7 - 2026-12-16

Four ways the library was quietly wrong, and what each one does now.

**A cue that could not be read was dropped in silence.** `parse_srt` and
`parse_vtt` caught the timestamp parser's error and skipped the block, so
`00:00:xx,000 --> 00:00:02,000` removed that caption from the video and the
command still exited 0. An out-of-range field was worse: `99:99:99,999` was
accepted and written to the ASS file as `100:40:40.00`. Both parsers now stop
with a `SubtitleError` (a `ValueError`, so the CLI's exit 2 is unchanged) that
names the cue index and the offending line, minutes and seconds past 59 are
rejected, a cue whose end comes before its start is rejected, and a block with
text but no timestamp line is reported instead of skipped. A stray cue number
with nothing under it still passes.

**One character decided the font for the whole file.** The default face was
the first one that covered *every* character, so a single emoji line knocked
IBM Plex Sans Arabic out of a 320-cue file and handed it to Noto Sans Arabic,
which has no Latin; every Latin run, URLs included, was then a borrowed glyph
drawn at roughly twice the caption size. The choice now scores each candidate
face on how many of the file's characters it cannot draw and takes the lowest
score, with ties going to the earlier Arabic-designed family. The general
faces that carry Arabic stay behind the Arabic-designed ones, which is the
order 0.1.5 settled on. Borrowed glyphs are now reported per cue - "cue 17 at
0:01:00.00 borrows 1 character(s)" - instead of one warning for the file that
could not say which caption was affected, and `--json` carries the same list.

**An interrupted burn left a truncated video with the finished name.** ffmpeg
wrote straight to the destination, so a Ctrl-C at 40% left a file that plays
as far as it got and looks like a complete export missing its tail. The encode
now goes to a temporary file beside the destination and is renamed into place
only on success; a failed or interrupted burn removes the temporary and leaves
whatever was at the destination untouched.

**An empty script gave the wrong error.** A whitespace-only `.txt` exited 2
with "plain text needs --duration SECONDS", which is about timing, not about
there being no text. Empty input now says the file is empty, on `build` and on
`burn --text`.

Nothing else moved: the CLI flags, the wrapping, the direction handling and the
ASS writer are as they were in 0.1.6. Transcription, multi-script support and
the rename are still scheduled for 2.0.0.

## 0.1.6 - 2026-12-16

The test that checks a Latin name is not split asked for Pillow's exact
backend, so the CI job that installs without Pillow - the one that proves the
estimate backend stands on its own - errored instead of testing anything. The
test now takes whichever backend is installed and asserts the same property on
both: the rule lives in the tokenizer, so it holds without Pillow too.

Nothing else changed. The direction wrap, the font order and the 0.93 to 1.04
band are as they were in 0.1.5.

Also: the README now says which font the demo pictures are set in and where to
get it, so the pictures are not mistaken for what a bare machine produces.

## 0.1.5 - 2026-12-16

Which font satar sets a caption in. No change to the ordering fix, the tests
or the calibration band.

0.1.4 preferred any installed font that could draw the whole line, which on a
machine without an Arabic-designed font that covers Latin and the percent sign
meant a general-purpose face: the size came out right and the Arabic looked
plain. The order is now:

1. A font drawn for Arabic that can also draw every character of the line -
   Cairo, Almarai, IBM Plex Sans Arabic, Tajawal, then the Noto Arabic
   families. One face, one size, and type made for the script.
2. Noto Sans Arabic, the face people expect, when nothing drawn for Arabic
   can cover the line. It is used anyway, with the borrowed glyph at libass's
   size and the warning that names fonts that would cover it.
3. Anything else that covers the line, DejaVu last.

The demo assets are regenerated with IBM Plex Sans Arabic, which is now
installed on the build machine, so the README shows an Arabic typeface rather
than a fallback. Cairo and Almarai were tried first, in the order above, and
both set the Arabic noticeably smaller than the Latin beside it at the same
size ("تقارير" next to "BNP Paribas"); IBM Plex Sans Arabic sets the two in
step, which is why the demo uses it. They stay first in the preference list,
so anyone who has them installed gets them.

Also fixed: `--font` defaulted to a family name rather than to "pick one", so
the font chosen by the rules above was measured with but never written into
the ASS style. The style now names the face that was measured.

## 0.1.4 - 2026-12-16

A caption that reads backwards, part two. 0.1.3 was wrong about the cause.

What was wrong: a line that opens with a digit or a Latin word - "12.5% من
عائدات قناة السويس", "700 مليون دولار", "تقارير BNP Paribas تتوقع" - was laid
out left to right by libass, so an Arabic caption read backwards and the
number came out at the far end of the line. 0.1.3 blamed the inline overrides
and removed them, which fixed some lines and left these.

The cause: libass takes the paragraph direction from the characters the line
opens with, and nothing in the text said otherwise. The overrides were a
second, separate fault - a split line is laid out per run, and that can come
out backwards too.

What satar does now:

- Every line that carries Arabic is wrapped in U+202B and U+202C. libass
  reads the direction from those two characters, so the line is laid out the
  way the text reads no matter what it opens with. Zero width, so no
  measurement changes, and a line with no Arabic is left alone.
- The direction is decided by the first strong character, not by counting
  letters: "تقارير BNP Paribas تتوقع" has more Latin letters than Arabic ones
  and is still an Arabic line.
- A font that can draw the whole line is preferred over one that needs a
  borrowed glyph, so the caption is one face at one size. Noto Sans Arabic
  has no `%`, and the borrowed `%` came out at twice the caption size.
- Inline overrides stay off by default, because they are what mirrors a
  split line. `--fallback-size match` turns them back on for anyone whose
  libass build keeps the order.

Checked by burning five lines through the CLI and reading the frames:
digits first, a Latin name in the middle, digits only, pure Arabic, and all of
them in one line. All five read right to left with the first word at the right
edge, and every glyph is the caption size. The frames are in the release
notes; `tests/test_render.py` checks that satar's line is drawn exactly as the
same text with the two characters written by hand, and differently from the
same text without them.

Also in this release: the demo text carries all five shapes again, including
the BNP Paribas line pulled in 0.1.3, and `docs/check_order.py` prints where
each word of a line lands.

## 0.1.3 - 2026-12-16

A caption that reads backwards. Found in the published demo, and worse than
the width bug it replaced.

What was wrong: satar split a line with inline ASS overrides (`\fn`/`\fs`)
to pin the size of characters the caption font could not draw. Splitting a
line hands the visual order of that line to whichever libass build is
installed, and builds disagree. On the machine that reported it the line came
out laid left to right, so an Arabic caption read backwards. Inline overrides
are gone from the default path; every line is now written in one piece and
libass orders it exactly as it would have without satar.

Two more things measured while chasing it, both now in the code:

- libass takes the paragraph direction from the alignment. A left-aligned
  Arabic caption is laid out left to right, which is why the repro at
  `--align` left showed it. `--align left` on Arabic text now maps to the
  right-hand alignment, because "left" for a reader of Arabic means the end
  of the line.
- A line that mixes Arabic with Latin letters is laid out in logical order
  even when the font covers both scripts (checked with Noto Sans Arabic,
  Noto Naskh Arabic and DejaVu Sans, and with a template match rather than
  by eye). Pure Arabic, and Arabic with digits or a percent sign, are
  ordered correctly. satar cannot order those runs without placing them
  itself, so it now says so: the CLI warns which caption line mixes scripts
  and why it will read wrong.

Not fixed in this release: the mixed-script ordering. Options are to place
each run with `\pos` and own the layout, or to carry a bidi implementation.
The demo text no longer mixes scripts, so the published example reads
correctly.

Also:

- The default font search prefers a font that can draw every character of
  the text, so the common case needs no substitution at all.
- `--fallback-size match` still exists for anyone who wants the pinned-size
  behaviour and knows their libass keeps the order.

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
