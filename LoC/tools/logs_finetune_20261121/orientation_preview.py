"""回転を反映する/しないフレームを並べた確認用画像を作る。"""
import sys
from pathlib import Path

import cv2
import numpy as np

out = Path(sys.argv[1])
rows = []
for name, second in [("train/IMG_7630", 600), ("train/IMG_7407", 300), ("test/IMG_7394", 300)]:
    d = Path("datasets") / name
    video = next(p for p in d.iterdir() if p.suffix.lower() in (".mov", ".mp4"))
    tiles = []
    for auto in (0, 1):
        cap = cv2.VideoCapture(str(video))
        cap.set(cv2.CAP_PROP_ORIENTATION_AUTO, auto)
        cap.set(cv2.CAP_PROP_POS_MSEC, second * 1000.0)
        ok, frame = cap.read()
        h, w = frame.shape[:2]
        scale = 300 / max(h, w)
        tile = cv2.resize(frame, (int(w * scale), int(h * scale)))
        canvas = np.full((300, 300, 3), 40, np.uint8)
        canvas[:tile.shape[0], :tile.shape[1]] = tile
        cv2.putText(canvas, f"{name.split('/')[1]} auto={auto}", (5, 290), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (0, 255, 255), 1)
        tiles.append(canvas)
    rows.append(np.hstack(tiles))
rec = cv2.imread("datasets/train/rec_20261117_184837/500.jpg")
h, w = rec.shape[:2]; s = 300 / max(h, w)
canvas = np.full((300, 600, 3), 40, np.uint8); t = cv2.resize(rec, (int(w * s), int(h * s)))
canvas[:t.shape[0], :t.shape[1]] = t
cv2.putText(canvas, "server rec (inference input)", (5, 290), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (0, 255, 255), 1)
rows.append(canvas)
cv2.imwrite(str(out), np.vstack(rows))
