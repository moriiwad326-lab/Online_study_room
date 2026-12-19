"""LoCModel の学習スクリプト。

前提: `tools/dataset_creation.py` でフレームとラベルを `datasets/train/<動画名>/` に作り、
`tools/build_features.py` で `features.npz` をキャッシュし、`tools/split_dataset.py` で
test 用の動画を `datasets/test/` に振り分け済みであること。ConvNeXt は freeze して事前キャッシュ
する方針なので、ここで学習するのは射影MLP + LSTM + 回帰ヘッド（約60万パラメータ）のみ。

損失は MSE ではなく Huber（SmoothL1Loss）。ラベルが VLM の自動生成でノイズを含むため、
外れ値に引っ張られにくい方が安全という判断（README「出力レンジと損失関数」）。

学習には `datasets/train/` だけを使う。ベストエポックの選択に使う検証データも train/ の中から
取る（test/ を選択に使うと test の数字が楽観的になるため）。学習が終わったらベストエポックの
重みで `datasets/test/` を1度だけ評価し、MAE / ACC などを表示する（`--no-test` で省略）。
チェックポイントだけを後から評価し直すには `evaluate.py` を使う。

train/ の中の検証の分割は既定で**動画単位**（`--split video`）。同一動画が train と val の両方に入ると
ConvNeXt 特徴から人物・部屋を手がかりに当てられてしまい、汎化性能を過大評価する。
旧挙動（動画ごとに末尾を検証に回す）は `--split tail` で、学習が回っているかの確認用。

`--label-smooth 5` でラベル系列に中央値フィルタをかける。qwen のラベルは分散の約6割が
独立ノイズなので、平滑化しないと val の数字がノイズに埋もれて比較できない（dataset.py 参照）。

数字の読み方の基準として、毎エポック「常に学習データの平均を出力するだけの予測器」の
MAE（baseline_MAE）を併記する。val_MAE がこれを下回っていなければ、モデルは何も学習
できていないのと同じ。

使い方:
    python LoC/training/train.py --split video --label-smooth 5 --epochs 50
    python LoC/training/train.py LoC/datasets/train --test LoC/datasets/test   # 置き場所を明示する場合
"""

from __future__ import annotations

import argparse
import copy
import sys
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

PACKAGE_ROOT = Path(__file__).resolve().parents[1]  # LoC/
if str(PACKAGE_ROOT) not in sys.path:
    sys.path.insert(0, str(PACKAGE_ROOT))

import numpy as np
import torch
import torch.nn as nn
from torch.utils.data import DataLoader

from models.core import build_model
from training.dataset import DEFAULT_TEST_DIR, DEFAULT_TRAIN_DIR, LoCSequenceDataset, build_datasets
from training.metrics import compute_metrics, format_report, per_video_metrics, predict
from paths import DEFAULT_CHECKPOINT

# Huber損失で二乗→線形に切り替わる誤差（LoC の点数単位、0〜100）。既定の 1.0 のままだと
# 0〜100 のスケールではほぼ L1 になる。qwen の段階の取り違え（25点以上の跳び）は外れ値として
# 線形に、属性による加減点の範囲（10点程度）の誤差は二乗で詰める
HUBER_BETA = 10.0


def run_epoch(
    model: nn.Module,
    loader: DataLoader,
    criterion: nn.Module,
    device: torch.device,
    optimizer: Optional[torch.optim.Optimizer] = None,
) -> Tuple[float, float]:
    """1エポック分を回して (平均損失, 平均絶対誤差) を返す。optimizer=None で評価のみ。"""
    is_train = optimizer is not None
    model.train(is_train)

    total_loss = 0.0
    total_abs_error = 0.0
    total_samples = 0

    with torch.set_grad_enabled(is_train):
        for img_feat, hand_feat, target in loader:
            img_feat = img_feat.to(device)
            hand_feat = hand_feat.to(device)
            target = target.to(device)

            prediction = model(img_feat, hand_feat)
            loss = criterion(prediction, target)

            if is_train:
                optimizer.zero_grad()
                loss.backward()
                optimizer.step()

            batch_size = target.size(0)
            total_loss += loss.item() * batch_size
            total_abs_error += (prediction - target).abs().sum().item()
            total_samples += batch_size

    if total_samples == 0:
        return float("nan"), float("nan")
    return total_loss / total_samples, total_abs_error / total_samples


def train(
    data_root: str | Path = DEFAULT_TRAIN_DIR,
    seq_len: int = 12,
    epochs: int = 50,
    batch_size: int = 32,
    learning_rate: float = 1e-3,
    weight_decay: float = 1e-4,
    val_ratio: float = 0.2,
    dropout: float = 0.2,
    checkpoint_path: Optional[str | Path] = DEFAULT_CHECKPOINT,
    device: Optional[str] = None,
    split: str = "video",
    val_videos: Optional[Sequence[str]] = None,
    label_smooth: int = 1,
    test_root: Optional[str | Path] = None,
    verbose: bool = True,
    use_image: bool = True,
    use_hand: bool = True,
    seed: Optional[int] = None,
) -> Dict[str, object]:
    """1回の学習を実行し、指標の辞書を返す。

    checkpoint_path=None でチェックポイントを保存しない（交差検証から呼ぶとき用）。
    test_root を渡すと、学習後にベストエポックの重みで test を評価し、結果を "test" に入れる。
    use_image / use_hand=False で ConvNeXt 特徴・手の特徴をモデルから外す（アブレーション用）。
    seed を渡すと重みの初期化とミニバッチの順序を固定する。
    """
    if seed is not None:
        torch.manual_seed(seed)
        np.random.seed(seed)
    torch_device = torch.device(device) if device else torch.device(
        "cuda" if torch.cuda.is_available() else "cpu"
    )

    train_set, val_set = build_datasets(
        data_root, seq_len=seq_len, val_ratio=val_ratio,
        split=split, val_videos=val_videos, label_smooth=label_smooth,
    )
    if len(train_set) == 0:
        raise ValueError(
            "学習サンプルが0件です。seq_len がフレーム数に対して長すぎるか、"
            "labels.csv が -1（判定不能）ばかりの可能性があります。"
        )

    # 「常に学習データの平均を出力する」だけの予測器の MAE。val_MAE がこれを下回って
    # いなければ、モデルは入力を一切使えていないのと同じ（ラベルノイズに埋もれている）。
    train_mean = float(train_set.label_values().mean())
    baseline_mae = (
        float(np.abs(val_set.label_values() - train_mean).mean()) if val_set else float("nan")
    )

    if verbose:
        print(f"train: {len(train_set)} サンプル / val: {len(val_set) if val_set else 0} サンプル "
              f"(seq_len={seq_len}, split={split}, label_smooth={label_smooth}, device={torch_device})")
        if split == "video" and val_set is not None:
            print(f"  学習に使う動画: {len(train_set.video_names())}本 / "
                  f"検証に回す動画: {val_set.video_names()}")
        print(f"  学習ラベル平均={train_mean:.3f} / 平均を出すだけの baseline_MAE={baseline_mae:.3f}")

    train_loader = DataLoader(train_set, batch_size=batch_size, shuffle=True)
    val_loader = DataLoader(val_set, batch_size=batch_size) if val_set else None

    # 画像特徴の次元は features.npz から決める（ConvNeXt は 768、アブレーションの DeiT-Small は 384）
    img_dim = int(train_set._image[0].shape[1])
    model = build_model(dropout=dropout, img_dim=img_dim,
                        use_image=use_image, use_hand=use_hand).to(torch_device)
    # Huber損失: 自動ラベルのノイズ（外れ値）に引っ張られにくくする
    criterion = nn.SmoothL1Loss(beta=HUBER_BETA)
    optimizer = torch.optim.Adam(model.parameters(), lr=learning_rate, weight_decay=weight_decay)

    if checkpoint_path is not None:
        checkpoint_path = Path(checkpoint_path)
        checkpoint_path.parent.mkdir(parents=True, exist_ok=True)

    best_score = float("inf")
    best = {"epoch": 0, "train_mae": float("nan"), "val_mae": float("nan")}
    best_state = None

    for epoch in range(1, epochs + 1):
        train_loss, train_mae = run_epoch(model, train_loader, criterion, torch_device, optimizer)
        message = f"Epoch [{epoch}/{epochs}] train_loss={train_loss:.4f} train_MAE={train_mae:.3f}"

        score = train_loss
        val_mae = float("nan")
        if val_loader is not None:
            val_loss, val_mae = run_epoch(model, val_loader, criterion, torch_device)
            message += f" val_loss={val_loss:.4f} val_MAE={val_mae:.3f}"
            score = val_loss
        if verbose:
            print(message)

        # 検証があれば検証損失、無ければ学習損失で best を更新する
        if score < best_score:
            best_score = score
            best = {"epoch": epoch, "train_mae": train_mae, "val_mae": val_mae}
            best_state = copy.deepcopy(model.state_dict())
            if checkpoint_path is not None:
                torch.save(
                    {
                        "model_state_dict": model.state_dict(),
                        "seq_len": seq_len,
                        "dropout": dropout,
                        "weight_decay": weight_decay,
                        "split": split,
                        "label_smooth": label_smooth,
                        "epoch": epoch,
                        "score": score,
                        # evaluate.py が test の baseline_MAE を出すのに使う
                        "train_mean": train_mean,
                        "use_image": use_image,
                        "use_hand": use_hand,
                        "img_dim": img_dim,
                        "seed": seed,
                    },
                    checkpoint_path,
                )

    metrics: Dict[str, object] = {
        "best_score": best_score,
        "best_epoch": float(best["epoch"]),
        "train_mae": float(best["train_mae"]),
        "val_mae": float(best["val_mae"]),
        "baseline_mae": baseline_mae,
        "train_samples": float(len(train_set)),
        "val_samples": float(len(val_set) if val_set else 0),
    }
    if verbose:
        print(f"best score={best_score:.4f} (epoch {best['epoch']}) "
              f"train_MAE={metrics['train_mae']:.3f} val_MAE={metrics['val_mae']:.3f} "
              f"baseline_MAE={baseline_mae:.3f}")
        if checkpoint_path is not None:
            print(f"checkpoint: {checkpoint_path}")

    if test_root is not None:
        # ベストエポックの重みに戻してから、test を1度だけ評価する
        if best_state is not None:
            model.load_state_dict(best_state)
        test_set = LoCSequenceDataset(test_root, seq_len=seq_len, subset="all",
                                      label_smooth=label_smooth)
        result = predict(model, test_set, torch_device)
        test_metrics = compute_metrics(result["pred"], result["true"], train_mean)
        metrics["test"] = test_metrics
        if verbose:
            print()
            print(format_report(test_metrics, title=f"test ({Path(test_root)})",
                                per_video=per_video_metrics(result, train_mean)))
    return metrics


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="LoCModel（集中度回帰）を学習する")
    parser.add_argument("data", nargs="?", default=str(DEFAULT_TRAIN_DIR),
                        help="学習データ（features.npz と labels.csv を含むディレクトリ、またはその親）。"
                             f"既定: {DEFAULT_TRAIN_DIR}")
    parser.add_argument("--test", default=str(DEFAULT_TEST_DIR),
                        help=f"学習後に評価する test データ。既定: {DEFAULT_TEST_DIR}")
    parser.add_argument("--no-test", action="store_true", help="学習後の test 評価を省略する")
    parser.add_argument("--seq-len", type=int, default=12, help="LSTM に入れる時系列長")
    parser.add_argument("--epochs", type=int, default=50)
    parser.add_argument("--batch-size", type=int, default=32)
    parser.add_argument("--lr", type=float, default=1e-3)
    parser.add_argument("--weight-decay", type=float, default=1e-4,
                        help="Adam の weight_decay（0で無効）")
    parser.add_argument("--val-ratio", type=float, default=0.2,
                        help="train の中から検証（ベストエポックの選択）に回す割合（0で検証なし）")
    parser.add_argument("--split", choices=("video", "tail"), default="video",
                        help="video: 動画単位で分割（既定・汎化性能を測るならこちら） / "
                             "tail: 動画ごとに末尾を検証に回す（同一動画が両側に入るためリークあり）")
    parser.add_argument("--val-videos", default=None,
                        help="検証に回す動画ディレクトリ名をカンマ区切りで明示（--split video のとき）")
    parser.add_argument("--label-smooth", type=int, default=1,
                        help="ラベル系列にかける中央値フィルタの幅（奇数。1で無効、推奨5）")
    parser.add_argument("--dropout", type=float, default=0.2)
    parser.add_argument("--checkpoint", default=str(DEFAULT_CHECKPOINT))
    parser.add_argument("--device", default=None, help="cpu / cuda（既定は自動判定）")
    parser.add_argument("--no-image", action="store_true",
                        help="ConvNeXt の画像特徴を使わない（アブレーション: 手の特徴だけで推定）")
    parser.add_argument("--no-hand", action="store_true",
                        help="MediaPipe の手の特徴を使わない（アブレーション: 画像特徴だけで推定）")
    parser.add_argument("--seed", type=int, default=None, help="乱数シード（既定は固定しない）")
    args = parser.parse_args(argv)

    train(
        data_root=args.data,
        seq_len=args.seq_len,
        epochs=args.epochs,
        batch_size=args.batch_size,
        learning_rate=args.lr,
        weight_decay=args.weight_decay,
        val_ratio=args.val_ratio,
        dropout=args.dropout,
        checkpoint_path=args.checkpoint,
        device=args.device,
        split=args.split,
        val_videos=[v for v in args.val_videos.split(",") if v] if args.val_videos else None,
        label_smooth=args.label_smooth,
        test_root=None if args.no_test else args.test,
        use_image=not args.no_image,
        use_hand=not args.no_hand,
        seed=args.seed,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
