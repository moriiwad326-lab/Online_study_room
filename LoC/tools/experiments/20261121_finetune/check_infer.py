"""ファインチューニング済みチェックポイントを LoCEngine が読めて、書き出した特徴と同じ値を出すか確かめる。"""
import sys
from pathlib import Path

import cv2
import numpy as np

sys.path.insert(0, "/mnt/c/Users/morii/develop/Online_Study_Room/LoC")
from inference.infer import LoCEngine

checkpoint, frame_dir, export_dir = sys.argv[1:4]
engine = LoCEngine(checkpoint)
print("presence:", "同梱" if engine.presence is not None else "なし")
exported = np.load(Path(export_dir) / "features.npz")
for i in (0, 50):
    image = cv2.imread(str(Path(frame_dir) / f"{exported['frames'][i]}.jpg"))
    feature = engine.image_extractor.extract(image)
    ref = exported["image"][i]
    print(i, "cos", float(feature @ ref / np.linalg.norm(feature) / np.linalg.norm(ref)))
session = engine.new_session()
outputs = [session.push(cv2.imread(str(Path(frame_dir) / f"{f}.jpg"))) for f in exported["frames"][:14]]
print("LoC:", [None if o is None else round(o, 1) for o in outputs[-3:]])
