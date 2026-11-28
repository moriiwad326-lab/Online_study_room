"""run_ablation.sh のチェックポイントを test で評価し直し、アブレーション表（平均 ± 標準偏差）を作る。

各条件・各シードについて evaluate.py の evaluate_checkpoint で test 全体と動画ごとの指標を出し、
条件ごとに 3 シードの平均と標準偏差を取る。在席判定器（presence）は画像特徴の上に載っているので、
凍結 ConvNeXt の条件（full / no_image / no_hand / seq1）は現行の checkpoints/presence.pt を
凍結特徴で、finetune / scratch はチェックポイントに同梱された判定器をその条件の特徴で評価する。

出力: ablation_table.md（表）と ablation_results.json（全シードの生の値）

    python LoC/tools/logs_ablation_20261128/aggregate.py
"""

from __future__ import annotations

import contextlib
import io
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
LOC = HERE.parents[1]
sys.path.insert(0, str(LOC))

import numpy as np
import torch

import presence
from dataset import DEFAULT_TEST_DIR, DEFAULT_TRAIN_DIR
from evaluate import evaluate_checkpoint

WORK = Path("~/ablation_20261128").expanduser()
SEEDS = (0, 1, 2)
CONDITIONS = [
    # (名前, 表の見出し, 区分)
    ("full", "フル構成（凍結 ConvNeXt + MediaPipe + LSTM 12枚）", "基準"),
    ("no_image", "ConvNeXt 削除（MediaPipe + LSTM）", "対照"),
    ("no_hand", "MediaPipe 削除（ConvNeXt + LSTM）", "対照"),
    ("seq1", "LSTM 前画像 0 枚（seq_len=1）", "対照"),
    ("finetune", "ConvNeXt をファインチューニング（stage 3・4）", "追加"),
    ("scratch", "ConvNeXt → 小型 CNN・スクラッチ学習", "追加"),
]
METRICS = [("mae", "test MAE ↓"), ("gain", "baseline との差 ↑"), ("acc_tol", "ACC±10 ↑"),
           ("macro_f1", "macro-F1 ↑"), ("worst_mae", "動画ごとの最大 MAE ↓"),
           ("rmse", "RMSE ↓"), ("pearson", "Pearson ↑")]


def presence_metrics(name: str, checkpoint: dict) -> dict:
    if "presence_state_dict" in checkpoint:
        state, threshold = checkpoint["presence_state_dict"], float(checkpoint.get("presence_threshold", 0.5))
        root = WORK / f"feat_{name}" / "test"
    else:
        old = torch.load(presence.DEFAULT_PRESENCE_CHECKPOINT, map_location="cpu")
        state, threshold = old["model_state_dict"], float(old.get("threshold", 0.5))
        root = DEFAULT_TEST_DIR
    model = presence.PresenceClassifier(state["mean"].numel())
    model.load_state_dict(state)
    videos = presence.load_samples([root])
    return presence.evaluate(model.eval(), np.concatenate([v[1] for v in videos]),
                             np.concatenate([v[2] for v in videos]), threshold)


def evaluate_run(cond: str, seed: int) -> dict:
    name = f"{cond}_s{seed}"
    path = WORK / "ckpt" / f"{name}.pt"
    checkpoint = torch.load(path, map_location="cpu")
    fine_tuned = "convnext_state_dict" in checkpoint or "cnn_state_dict" in checkpoint
    test_root = WORK / f"feat_{name}" / "test" if fine_tuned else DEFAULT_TEST_DIR
    with contextlib.redirect_stdout(io.StringIO()):
        result = evaluate_checkpoint(path, test_root=test_root, train_root=DEFAULT_TRAIN_DIR)
    overall = result["overall"]
    worst = max(result["per_video"], key=lambda row: row["mae"])
    return {
        "name": name, "epoch": checkpoint.get("epoch"),
        "mae": overall["mae"], "rmse": overall["rmse"], "r2": overall["r2"], "pearson": overall["pearson"],
        "acc": overall["acc"], "acc_tol": overall["acc_tol"], "macro_f1": overall["macro_f1"],
        "baseline_mae": overall["baseline_mae"], "gain": overall["baseline_mae"] - overall["mae"],
        "worst_mae": worst["mae"], "worst_video": worst["video"],
        "per_video_mae": {row["video"]: row["mae"] for row in result["per_video"]},
        "presence": presence_metrics(name, checkpoint),
    }


def fmt(values, digits=2) -> str:
    arr = np.asarray(values, dtype=float)
    return f"{arr.mean():.{digits}f} ± {arr.std(ddof=1):.{digits}f}" if len(arr) > 1 else f"{arr.mean():.{digits}f}"


def main() -> int:
    results = {}
    for cond, _, _ in CONDITIONS:
        runs = [evaluate_run(cond, s) for s in SEEDS if (WORK / "ckpt" / f"{cond}_s{s}.pt").exists()]
        if runs:
            results[cond] = runs
            print(f"{cond}: " + " / ".join(f"s{r['name'][-1]} MAE={r['mae']:.3f}" for r in runs), flush=True)
    (HERE / "ablation_results.json").write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")

    full_mae = np.mean([r["mae"] for r in results["full"]]) if "full" in results else None
    lines = ["| 区分 | 条件 | " + " | ".join(label for _, label in METRICS) + " | ΔMAE（対フル） |",
             "|" + "---|" * (len(METRICS) + 3)]
    for cond, title, kind in CONDITIONS:
        if cond not in results:
            continue
        runs = results[cond]
        cells = [fmt([r[k] for r in runs], 3 if k == "acc_tol" or k == "macro_f1" or k == "pearson" else 2)
                 for k, _ in METRICS]
        delta = "—" if cond == "full" or full_mae is None else \
            f"{np.mean([r['mae'] for r in runs]) - full_mae:+.2f}"
        lines.append(f"| {kind} | {title} | " + " | ".join(cells) + f" | {delta} |")

    lines += ["", "在席判定器（presence）の test 成績（画像特徴ごと）", "",
              "| 画像特徴 | accuracy | 不在の検出率 ↑ | 在席→不在の誤り ↓ |", "|---|---|---|---|"]
    for cond, title in (("full", "凍結 ConvNeXt（現行 presence.pt）"), ("finetune", "ファインチューニング後の ConvNeXt"),
                        ("scratch", "スクラッチ小型 CNN")):
        if cond in results:
            ps = [r["presence"] for r in results[cond]]
            lines.append(f"| {title} | {fmt([p['accuracy'] for p in ps], 3)} | "
                         f"{fmt([p['absent_recall'] for p in ps], 3)} | {fmt([p['present_as_absent'] for p in ps], 3)} |")

    worst = ["", "最大 MAE の動画（シードごと）", ""]
    for cond in results:
        worst.append(f"- {cond}: " + ", ".join(f"{r['worst_video']} ({r['worst_mae']:.1f})" for r in results[cond]))
    table = "\n".join(lines + worst) + "\n"
    (HERE / "ablation_table.md").write_text(table, encoding="utf-8")
    print()
    print(table)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
