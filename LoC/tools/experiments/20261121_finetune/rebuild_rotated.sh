#!/bin/bash
# 元の特徴が縦向き（回転を反映）で作られていた動画だけ、回転を反映してキャッシュを作り直す
set -e
cd /mnt/c/Users/morii/develop/Online_Study_Room/LoC
PY=~/develop/Online_Study_Room/.venv/bin/python
FILTER='HF_TOKEN|use_fast|Loading weights|LOAD REPORT|classifier\.|^Key|^-+\+|^Notes|UNEXPECTED|hevc|UserWarning|from_numpy'
mapfile -t V < <(sed 's|^|datasets/|' tools/experiments/20261121_finetune/rotate_videos.txt | tr -d '\r')
echo "${#V[@]} videos"
$PY -u tools/build_frame_cache.py "${V[@]}" --cache-dir ~/loc_cache/frames --workers 8 --overwrite --auto-rotate 2>&1 | grep -v -E "$FILTER"
$PY -u - <<'PYEOF' 2>&1 | grep -v -E "$FILTER"
import sys
from pathlib import Path
sys.path.insert(0, "tools")
import build_frame_cache as b
b.verify(b.list_video_dirs(["datasets/train", "datasets/test"]), Path.home() / "loc_cache/frames")
PYEOF
