"""動画ごとに回転メタデータと、今の features.npz がどちらの向きで作られたかを一覧にする。"""
import sys
from pathlib import Path

import cv2

sys.path.insert(0, "tools")
from build_frame_cache import find_video_file, list_video_dirs

upright = {line.strip() for line in open("tools/experiments/20261121_finetune/rotate_videos.txt", encoding="utf-8") if line.strip()}
for d in list_video_dirs(["datasets/train", "datasets/test"]):
    video = find_video_file(d)
    key = f"{d.parent.name}/{d.name}"
    if video is None or any(d.glob("*.jpg")):
        continue
    cap = cv2.VideoCapture(str(video))
    meta = cap.get(cv2.CAP_PROP_ORIENTATION_META)
    cap.set(cv2.CAP_PROP_ORIENTATION_AUTO, 0)
    raw = (int(cap.get(3)), int(cap.get(4)))
    current = "縦向き（回転を反映）" if key in upright else "回転を反映せず"
    need = "要作り直し" if key not in upright and meta % 360 != 0 else ""
    print(f"{key}\tmeta={meta:.0f}\traw={raw[0]}x{raw[1]}\t{current}\t{need}")
