#!/bin/bash
# 横倒し・上下逆さまのまま特徴を作っていた 9 本を、正立のフレームで作り直す。
# 1) convert_frame_from_video（回転を反映するよう修正済み）で 5 秒おきに切り出す
# 2) build_features.py で features.npz（ConvNeXt + MediaPipe Hands）を作る
# 3) フレーム番号が元と一致することを確かめ、元を features_pre_upright_20261121.npz に退避して置き換える
# 4) ファインチューニング用の画像キャッシュも作り直し、全 60 本を突き合わせる
set -eo pipefail
LOC=/mnt/c/Users/morii/develop/Online_Study_Room/LoC
PY=~/develop/Online_Study_Room/.venv/bin/python
WORK=~/loc_upright
FILTER='HF_TOKEN|use_fast|Loading weights|LOAD REPORT|classifier\.|^Key|^-+\+|^Notes|UNEXPECTED|hevc|h264|NULL @|mov,mp4|UserWarning|from_numpy|libEGL|gl_context|W0000|I0000|inference_feedback|landmark_projection'
cd $LOC
mapfile -t V < <(tr -d '\r' < tools/experiments/20261121_finetune/rotate_fix_videos.txt)
rm -rf $WORK
echo "== 1) 正立で切り出し"
for v in "${V[@]}"; do
  split=${v%%/*}; name=${v#*/}
  video=$(find "datasets/$v" -maxdepth 1 -type f \( -iname "*.mov" -o -iname "*.mp4" \) | head -1)
  $PY tools/convert_frame_from_video.py "$video" --output "$WORK/$split" --rate 5 2>&1 | grep -v -E "$FILTER" || true
done
echo "== 2) 特徴を作る"
for split in train test; do
  [ -d "$WORK/$split" ] && $PY -u tools/build_features.py "$WORK/$split" --batch-size 32 2>&1 | grep -v -E "$FILTER" | grep -v " フレーム$" || true
done
echo "== 3) 置き換え"
$PY - "${V[@]}" <<'PYEOF'
import shutil, sys
from pathlib import Path
import numpy as np
work = Path.home() / "loc_upright"
for v in sys.argv[1:]:
    old_path = Path("datasets") / v / "features.npz"
    new_path = work / v / "features.npz"
    old, new = np.load(old_path), np.load(new_path)
    if not np.array_equal(old["frames"], new["frames"]):
        raise SystemExit(f"{v}: フレーム番号が一致しません old={len(old['frames'])} new={len(new['frames'])}")
    cos = (old["image"] * new["image"]).sum(1) / np.linalg.norm(old["image"], axis=1) / np.linalg.norm(new["image"], axis=1)
    hand_change = float(np.abs(old["hand"] - new["hand"]).mean())
    backup = old_path.with_name("features_pre_upright_20261121.npz")
    if not backup.exists():
        shutil.copyfile(old_path, backup)
    shutil.copyfile(new_path, old_path)
    print(f"  {v}: {len(new['frames'])} フレーム 画像特徴の cos(旧,新) 平均={cos.mean():.3f} 手特徴の平均変化={hand_change:.4f} → 置き換え")
PYEOF
echo "== 4) 画像キャッシュ"
$PY -u tools/build_frame_cache.py "${V[@]/#/datasets/}" --cache-dir ~/loc_cache/frames --workers 8 --overwrite 2>&1 | grep -v -E "$FILTER"
$PY -u - <<'PYEOF' 2>&1 | grep -v -E "$FILTER"
import sys
from pathlib import Path
sys.path.insert(0, "tools")
import build_frame_cache as b
b.verify(b.list_video_dirs(["datasets/train", "datasets/test"]), Path.home() / "loc_cache/frames")
PYEOF
