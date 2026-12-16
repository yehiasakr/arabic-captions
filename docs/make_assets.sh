#!/usr/bin/env bash
# Regenerate the pictures and the demo clip in docs/.
#
#   ./docs/make_assets.sh
#
# Needs ffmpeg with libass, and sutur importable (pip install -e .).
set -euo pipefail
cd "$(dirname "$0")/.."

BACKDROP=${TMPDIR:-/tmp}/sutur-backdrop.mp4

echo "backdrop"
ffmpeg -hide_banner -y -loglevel error \
  -f lavfi -i "gradients=s=1080x1920:c0=0x101c2b:c1=0x33404f:c2=0x16202c:speed=0.006:d=15:r=30" \
  -vf "vignette=PI/5" -c:v libx264 -preset veryfast -crf 24 -pix_fmt yuv420p "$BACKDROP"

echo "before: character-count wrapping"
python3 docs/naive_wrap.py examples/demo.txt "${TMPDIR:-/tmp}/sutur-before.ass"
ffmpeg -hide_banner -y -loglevel error -i "$BACKDROP" -ss 2 \
  -vf "ass=${TMPDIR:-/tmp}/sutur-before.ass" -frames:v 1 docs/before.png

echo "after: sutur"
python3 -m sutur.cli burn "$BACKDROP" -o docs/demo.mp4 \
  --text examples/demo.txt --preset reels --crf 24 --speed veryfast --ass-out docs/demo.ass
ffmpeg -hide_banner -y -loglevel error -i docs/demo.mp4 -ss 2 -frames:v 1 docs/after.png
ffmpeg -hide_banner -y -loglevel error -i docs/demo.mp4 -ss 9.5 -frames:v 1 docs/after-quote.png

echo "small copies for the README"
for name in before after after-quote; do
  ffmpeg -hide_banner -y -loglevel error -i "docs/$name.png" -vf "scale=540:-1" "docs/$name-small.png"
done

echo "looping GIF for the top of the README"
ffmpeg -hide_banner -y -loglevel error -ss 1.2 -t 3 -i docs/demo.mp4 \
  -filter_complex "[0:v]fps=8,scale=340:-1:flags=lanczos,split[a][b];[a]palettegen=max_colors=40:stats_mode=diff[p];[b][p]paletteuse=dither=bayer:bayer_scale=3" \
  -loop 0 docs/demo.gif

ls -la docs
