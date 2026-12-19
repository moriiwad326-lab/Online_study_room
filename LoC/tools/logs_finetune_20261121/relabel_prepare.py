"""ラベルの向き依存を調べるパイロット用に、同じフレームを正立・回転を反映しない向きの両方で用意する。"""
import shutil
import sys
from pathlib import Path

import cv2
import numpy as np

LOC = Path("/mnt/c/Users/morii/develop/Online_Study_Room/LoC")
out_root = Path(sys.argv[1])
for split, name in [("test", "IMG_7636"), ("train", "IMG_7631")]:
    d = LOC / "datasets" / split / name
    frames = np.load(d / "features.npz")["frames"]
    upright_src = Path.home() / "loc_upright" / split / name
    (out_root / name / "upright").mkdir(parents=True, exist_ok=True)
    (out_root / name / "raw").mkdir(parents=True, exist_ok=True)
    video = next(p for p in d.iterdir() if p.suffix.lower() in (".mov", ".mp4"))
    cap = cv2.VideoCapture(str(video))
    cap.set(cv2.CAP_PROP_ORIENTATION_AUTO, 0)
    for sec in frames:
        shutil.copyfile(upright_src / f"{sec}.jpg", out_root / name / "upright" / f"{sec}.jpg")
        cap.set(cv2.CAP_PROP_POS_MSEC, float(sec) * 1000.0)
        ok, frame = cap.read()
        cv2.imwrite(str(out_root / name / "raw" / f"{sec}.jpg"), frame)
    print(name, len(frames))
