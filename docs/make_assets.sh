#!/usr/bin/env bash
# Regenerate the pictures and the demo clip in docs/.
#
#   ./docs/make_assets.sh
#
# Needs ffmpeg with libass, and satar importable (pip install -e .).
set -euo pipefail
cd "$(dirname "$0")/.."

BACKDROP=${TMPDIR:-/tmp}/satar-backdrop.mp4

echo "backdrop"
ffmpeg -hide_banner -y -loglevel error \
  -f lavfi -i "gradients=s=1080x1920:c0=0x101c2b:c1=0x33404f:c2=0x16202c:speed=0.006:d=15:r=30" \
  -vf "vignette=PI/5" -c:v libx264 -preset veryfast -crf 24 -pix_fmt yuv420p "$BACKDROP"

echo "before: character-count wrapping"
python3 docs/naive_wrap.py examples/demo.txt "${TMPDIR:-/tmp}/satar-before.ass"
ffmpeg -hide_banner -y -loglevel error -i "$BACKDROP" -ss 2 \
  -vf "ass=${TMPDIR:-/tmp}/satar-before.ass" -frames:v 1 docs/before.png

echo "after: satar"
python3 -m satar.cli burn "$BACKDROP" -o docs/demo.mp4 \
  --text examples/demo.txt --preset reels --crf 24 --speed veryfast --ass-out docs/demo.ass
ffmpeg -hide_banner -y -loglevel error -i docs/demo.mp4 -ss 2 -frames:v 1 docs/after.png
ffmpeg -hide_banner -y -loglevel error -i docs/demo.mp4 -ss 9.5 -frames:v 1 docs/after-quote.png

echo "small copies for the README"
for name in before after after-quote; do
  ffmpeg -hide_banner -y -loglevel error -i "docs/$name.png" -vf "scale=540:-1" "docs/$name-small.png"
done

echo "looping GIF for the top of the README"
ffmpeg -hide_banner -y -loglevel error -ss 1.2 -t 3.5 -i docs/demo.mp4 \
  -filter_complex "[0:v]fps=10,scale=380:-1:flags=lanczos,split[a][b];[a]palettegen=max_colors=48:stats_mode=diff[p];[b][p]paletteuse=dither=bayer:bayer_scale=3" \
  -loop 0 docs/demo.gif

ls -la docs
