"""旧特徴/正立の特徴で学習した各3モデルの、動画ごとの MAE と予測平均・正解平均を並べる。"""
import sys
from pathlib import Path

import numpy as np
import torch

LOC = Path("/mnt/c/Users/morii/develop/Online_Study_Room/LoC")
sys.path.insert(0, str(LOC))
from models.core import build_model
from training.dataset import LoCSequenceDataset
from training.metrics import predict

VAL = ["IMG_7631", "IMG_7632", "IMG_7643", "IMG_7657", "rec_20261104_230717", "rec_20261111_223224",
       "rec_20261116_181117", "rec_20261117_220759"]
CHANGED = {"IMG_7393", "IMG_7407", "IMG_7411", "IMG_7601", "IMG_7630", "IMG_7631", "IMG_7632", "IMG_7394", "IMG_7636"}
roots = {"old": Path.home() / "loc_old", "upright": LOC / "datasets"}
dev = torch.device("cuda")
rows = {}
for cond, root in roots.items():
    sets = {"val": LoCSequenceDataset(root / "train", seq_len=12, subset="val", split="video", val_videos=VAL, label_smooth=5),
            "test": LoCSequenceDataset(root / "test", seq_len=12, subset="all", label_smooth=5)}
    for run in (1, 2, 3):
        ck = torch.load(LOC / f"checkpoints/compare_{cond}_{run}.pt", map_location=dev)
        model = build_model(dropout=0.2).to(dev); model.load_state_dict(ck["model_state_dict"]); model.eval()
        for part, ds in sets.items():
            with torch.no_grad():
                r = predict(model, ds, dev)
            for v in np.unique(r["video"]):
                m = r["video"] == v
                rows.setdefault((part, v), {}).setdefault(cond, []).append(
                    (np.abs(r["pred"][m] - r["true"][m]).mean(), r["pred"][m].mean(), r["true"][m].mean()))
print(f"{'':5} {'動画':24} {'旧MAE':>7} {'正立MAE':>8} | {'旧予測':>6} {'正立予測':>8} {'正解':>6}")
for (part, v), d in sorted(rows.items()):
    o, u = np.array(d["old"]), np.array(d["upright"])
    mark = " ←向きを直した" if v in CHANGED else ""
    print(f"{part:5} {v[:24]:24} {o[:,0].mean():7.2f} {u[:,0].mean():8.2f} | {o[:,1].mean():6.1f} {u[:,1].mean():8.1f} {o[:,2].mean():6.1f}{mark}")
