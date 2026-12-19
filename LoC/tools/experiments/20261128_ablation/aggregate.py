"""run_ablation.sh のチェックポイントを test で評価し直し、アブレーション表（平均 ± 標準偏差）を作る。

各条件・各シードについて evaluate.py の evaluate_checkpoint で test 全体と動画ごとの指標を出し、
条件ごとに 3 シードの平均と標準偏差を取る。在席判定器（presence）は画像特徴の上に載っているので、
凍結 ConvNeXt の条件（full / no_image / no_hand / seq1）は現行の checkpoints/presence.pt を
凍結特徴で、finetune / scratch はチェックポイントに同梱された判定器をその条件の特徴で評価する。

さらに test の不確かさを見るため、動画単位のブートストラップで 95% 信頼区間を出す
（`bootstrap`）。1回ごとに test の動画を重複ありで選び直し、同時にシードも重複ありで選び直す。
動画とシードの選び直しは全条件で共通にするので、ΔMAE は対応のある比較になる
（finetune は同じシードの full から初期化しているので、シードの対応にも意味がある）。

出力: ablation_table.md（表）と ablation_results.json（全シードの生の値）

    python LoC/tools/experiments/20261128_ablation/aggregate.py
"""

from __future__ import annotations

import contextlib
import io
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
LOC = HERE.parents[2]
sys.path.insert(0, str(LOC))

import numpy as np
import torch

from models import presence
from training.dataset import DEFAULT_TEST_DIR, DEFAULT_TRAIN_DIR
from training.evaluate import evaluate_checkpoint

WORK = Path("~/ablation_20261128").expanduser()
SEEDS = tuple(range(10))
BOOTSTRAP_ITERATIONS = 10000
CONDITIONS = [
    # (名前, 表の見出し, 区分)
    ("full", "フル構成（凍結 ConvNeXt + MediaPipe + LSTM 12枚）", "基準"),
    ("no_image", "ConvNeXt 削除（MediaPipe + LSTM）", "対照"),
    ("no_hand", "MediaPipe 削除（ConvNeXt + LSTM）", "対照"),
    ("seq1", "LSTM 前画像 0 枚（seq_len=1）", "対照"),
    ("finetune", "ConvNeXt をファインチューニング（stage 3・4）", "追加"),
    ("scratch", "ConvNeXt → 小型 CNN・スクラッチ学習", "追加"),
    ("vit_frozen", "凍結 ConvNeXt → 凍結 ViT（DeiT-Small）", "置換"),
    ("vit_finetune", "ViT（DeiT-Small）をファインチューニング（後半 6/12 ブロック）", "置換"),
]
# 凍結 DeiT 特徴（export_vit_features.py の書き出し先）
VIT_FROZEN_FEATURES = WORK / "feat_vit_frozen"
# ブートストラップで対応のある差を出す組（比べる条件, 基準の条件）。フル構成との差は全条件で出す
PAIRS = [("vit_frozen", "full"), ("vit_finetune", "finetune"), ("vit_finetune", "vit_frozen"),
         ("finetune", "full")]
METRICS = [("mae", "test MAE ↓"), ("gain", "baseline との差 ↑"), ("acc_tol", "ACC±10 ↑"),
           ("macro_f1", "macro-F1 ↑"), ("worst_mae", "動画ごとの最大 MAE ↓"),
           ("rmse", "RMSE ↓"), ("pearson", "Pearson ↑")]


_vit_frozen_presence = None


def vit_frozen_presence():
    """凍結 DeiT 特徴の在席判定器。現行の presence.pt は凍結 ConvNeXt（768次元）用で使えないので、
    finetune.py と同じく train/ の特徴で学習し直す（特徴はシードによらないので1度だけ）。"""
    global _vit_frozen_presence
    if _vit_frozen_presence is None:
        videos = presence.load_samples([VIT_FROZEN_FEATURES / "train"])
        model = presence.fit(np.concatenate([v[1] for v in videos]), np.concatenate([v[2] for v in videos]))
        _vit_frozen_presence = model.state_dict()
    return _vit_frozen_presence


def presence_metrics(name: str, checkpoint: dict) -> dict:
    if name.startswith("vit_frozen"):
        state, threshold = vit_frozen_presence(), 0.5
        root = VIT_FROZEN_FEATURES / "test"
    elif "presence_state_dict" in checkpoint:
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
    fine_tuned = any(k in checkpoint for k in ("convnext_state_dict", "cnn_state_dict", "vit_state_dict"))
    if cond == "vit_frozen":
        test_root = VIT_FROZEN_FEATURES / "test"
    else:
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
        "per_video": {row["video"]: {"n": int(row["n"]), "mae": row["mae"], "acc_tol": row["acc_tol"]}
                      for row in result["per_video"]},
        "presence": presence_metrics(name, checkpoint),
    }


def bootstrap(results: dict, iterations: int = BOOTSTRAP_ITERATIONS, seed: int = 0) -> dict:
    """動画とシードを重複ありで選び直し、MAE・ACC±10 とフル構成との差の分布を返す。

    戻り値: {条件: {"mae": (B,), "acc_tol": (B,), "d_mae": (B,), "d_acc_tol": (B,)}}
    1回の値は「選んだ動画のサンプルを全部まとめた MAE」（動画ごとの MAE を窓の数で重み付け）を
    選んだシードで平均したもの。
    """
    conds = list(results)
    num_seeds = min(len(results[c]) for c in conds)  # 全条件で揃っているシードだけを使う
    videos = sorted(results[conds[0]][0]["per_video"])
    n = np.array([results[conds[0]][0]["per_video"][v]["n"] for v in videos], dtype=float)
    # (条件, シード, 動画) の配列
    mae = {c: np.array([[r["per_video"][v]["mae"] for v in videos] for r in results[c][:num_seeds]]) for c in conds}
    tol = {c: np.array([[r["per_video"][v]["acc_tol"] for v in videos] for r in results[c][:num_seeds]]) for c in conds}

    rng = np.random.default_rng(seed)
    v_idx = rng.integers(len(videos), size=(iterations, len(videos)))
    s_idx = rng.integers(num_seeds, size=(iterations, num_seeds))
    weight = np.zeros((iterations, len(videos)))
    np.add.at(weight, (np.arange(iterations)[:, None], v_idx), n[v_idx])
    weight /= weight.sum(1, keepdims=True)  # (B, 動画) 選ばれた回数 × 窓の数

    out = {}
    for c in conds:
        # シードを選び直して平均した動画ごとの値 (B, 動画)
        mae_v = mae[c][s_idx].mean(1)
        tol_v = tol[c][s_idx].mean(1)
        out[c] = {"mae": (weight * mae_v).sum(1), "acc_tol": (weight * tol_v).sum(1)}
    for c in conds:
        out[c]["d_mae"] = out[c]["mae"] - out["full"]["mae"]
        out[c]["d_acc_tol"] = out[c]["acc_tol"] - out["full"]["acc_tol"]
    out["_pairs"] = {(a, b): {"d_mae": out[a]["mae"] - out[b]["mae"], "d_acc_tol": out[a]["acc_tol"] - out[b]["acc_tol"]}
                     for a, b in PAIRS if a in out and b in out}
    out["_meta"] = {"num_seeds": num_seeds, "num_videos": len(videos), "iterations": iterations}
    return out


def ci(values, digits=2) -> str:
    lo, hi = np.percentile(values, [2.5, 97.5])
    return f"[{lo:.{digits}f}, {hi:.{digits}f}]"


def fmt(values, digits=2) -> str:
    arr = np.asarray(values, dtype=float)
    return f"{arr.mean():.{digits}f} ± {arr.std(ddof=1):.{digits}f}" if len(arr) > 1 else f"{arr.mean():.{digits}f}"


def main() -> int:
    results = {}
    for cond, _, _ in CONDITIONS:
        # 学習中もチェックポイントは途中保存されるので、run_ablation.sh が完了印を付けた回だけを使う
        runs = [evaluate_run(cond, s) for s in SEEDS if (HERE / "runs" / f"{cond}_s{s}.done").exists()]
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
                        ("scratch", "スクラッチ小型 CNN"), ("vit_frozen", "凍結 DeiT-Small（train で学習し直し）"),
                        ("vit_finetune", "ファインチューニング後の DeiT-Small")):
        if cond in results:
            ps = [r["presence"] for r in results[cond]]
            lines.append(f"| {title} | {fmt([p['accuracy'] for p in ps], 3)} | "
                         f"{fmt([p['absent_recall'] for p in ps], 3)} | {fmt([p['present_as_absent'] for p in ps], 3)} |")

    boot = bootstrap(results)
    meta = boot.pop("_meta")
    pairs = boot.pop("_pairs")
    lines += ["", f"動画単位ブートストラップ（test {meta['num_videos']} 本 × シード {meta['num_seeds']} 個を"
              f"重複ありで選び直す、{meta['iterations']:,} 回）の 95% 信頼区間", "",
              "| 条件 | test MAE | ΔMAE（対フル） | ΔMAE の符号が逆になる割合 | ACC±10 | ΔACC±10（対フル） |",
              "|---|---|---|---|---|---|"]
    for cond, title, _ in CONDITIONS:
        if cond not in boot:
            continue
        b = boot[cond]
        if cond == "full":
            delta = flip = d_tol = "—"
        else:
            delta = ci(b["d_mae"])
            # 平均の ΔMAE と逆向き（改善なら悪化側、悪化なら改善側）に出た割合 ≒ 片側 p 値
            sign = np.sign(b["d_mae"].mean())
            flip = f"{float((np.sign(b['d_mae']) != sign).mean()):.4f}"
            d_tol = ci(b["d_acc_tol"], 3)
        lines.append(f"| {title} | {ci(b['mae'])} | {delta} | {flip} | {ci(b['acc_tol'], 3)} | {d_tol} |")

    if pairs:
        titles = {c: t for c, t, _ in CONDITIONS}
        lines += ["", "対応のある比較（同じブートストラップ標本で 比べる条件 − 基準の条件）", "",
                  "| 比べる条件 | 基準の条件 | 平均 ΔMAE | ΔMAE 95% CI | 符号が逆になる割合 | ΔACC±10 95% CI |",
                  "|---|---|---|---|---|---|"]
        for (a, b), d in pairs.items():
            sign = np.sign(d["d_mae"].mean())
            flip = float((np.sign(d["d_mae"]) != sign).mean())
            lines.append(f"| {titles[a]} | {titles[b]} | {d['d_mae'].mean():+.2f} | {ci(d['d_mae'])} | "
                         f"{flip:.4f} | {ci(d['d_acc_tol'], 3)} |")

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
