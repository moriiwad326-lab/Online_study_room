"""複数のチェックポイントを test の「旧8本」「新規録画(rec_*)」「全体」に分けて評価する。

使い方（LoC/ で実行）:
    python tools/experiments/20261117_recordings/compare_checkpoints.py checkpoints/a.pt checkpoints/b.pt
"""
import sys
from pathlib import Path

LOC = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(LOC))

import numpy as np
import torch

from models.core import build_model
from training.dataset import DEFAULT_TEST_DIR, LoCSequenceDataset
from training.metrics import compute_metrics, predict

device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
print(f"{'checkpoint':<44} {'subset':<6} {'n':>5} {'MAE':>6} {'RMSE':>6} {'R2':>6} {'r':>6} {'ACC':>6} {'±10':>6} {'base':>6} ep")
for ckpt in sys.argv[1:]:
    state = torch.load(ckpt, map_location=device)
    model = build_model(dropout=float(state.get("dropout", 0.2)))
    model.load_state_dict(state["model_state_dict"])
    model.to(device).eval()
    ds = LoCSequenceDataset(DEFAULT_TEST_DIR, seq_len=int(state.get("seq_len", 12)), subset="all",
                            label_smooth=int(state.get("label_smooth", 5)))
    with torch.no_grad():
        res = predict(model, ds, device)
    is_new = np.char.startswith(res["video"].astype(str), "rec_")
    for name, mask in (("old8", ~is_new), ("new6", is_new), ("all", np.ones_like(is_new))):
        m = compute_metrics(res["pred"][mask], res["true"][mask], state.get("train_mean"))
        base = m.get("baseline_mae", float("nan"))
        print(f"{Path(ckpt).name:<44} {name:<6} {int(mask.sum()):5d} {m['mae']:6.2f} {m['rmse']:6.2f} "
              f"{m['r2']:6.3f} {m['pearson']:6.3f} {m['acc']:6.3f} {m['acc_tol']:6.3f} {base:6.2f} {state.get('epoch')}")
