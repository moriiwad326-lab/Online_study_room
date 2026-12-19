"""ConvNeXt の後半ステージまで含めて LoCModel をファインチューニングする。

`train.py` は ConvNeXt を凍結して事前キャッシュした 768次元特徴の上で射影MLP + LSTM + ヘッドだけを
学習する。ここでは `tools/build_frame_cache.py` が作った 224px の画像キャッシュから ConvNeXt を
通し、後半 `--train-stages` ステージ（既定 2 = stage 3・4、ConvNeXt の約96%のパラメータ）にも
勾配を流す。手の特徴（MediaPipe）は学習できないので `features.npz` のものをそのまま使う。

学習の進め方:
- ヘッド（LoCModel）は `--init`（既定 checkpoints/loc_model.pt）から初期化する。凍結特徴で
  学習済みのヘッドから始めると、エポック0の時点で凍結モデルと同じ成績になり、そこから
  backbone を少しずつ動かせる。ヘッドだけをゼロから学習し直す必要がない。
- backbone の学習率はヘッドより2桁小さくする（`--backbone-lr`）。動画が40本ほどしかなく、
  大きく動かすと人物・部屋を覚えて過学習するため。
- 1サンプルは「連続する seq_len + W - 1 フレームのチャンク」で、そこから W 本の窓を作る。
  隣り合う窓はフレームを共有するので、窓ごとに ConvNeXt を通すより W 倍近く速い。
- 画像の拡張（ランダムな拡大・明るさ/コントラスト）はチャンク単位で同じものをかける
  （時系列の中でフレームごとに見え方が変わると、手の速度や動きの手がかりと矛盾するため）。
- 検証は `train.py` と同じく train/ の中の動画単位。ベストエポックは val の Huber 損失で選ぶ。

学習後:
1. ベストの重みで train/ と test/ の全フレームの特徴を出し直し、`--export-dir` に
   `features.npz`（+ labels.csv・attributes.jsonl）として書き出す。`evaluate.py` や
   `presence.py` はこのディレクトリを渡せばそのまま使える。
2. test を1度だけ評価し、凍結モデル（`--init`）の test 成績と並べて表示する。
3. 在席判定器（presence.py）は ConvNeXt 特徴の上に載っているので、新しい特徴で学習し直し、
   同じチェックポイントに入れる（infer.py はチェックポイントに入っている方を優先して使う）。

使い方（WSL の CUDA 環境で）:
    python LoC/tools/build_frame_cache.py --cache-dir ~/loc_cache/frames --workers 8 --verify
    python LoC/finetune.py --cache-dir ~/loc_cache/frames --export-dir ~/loc_cache/features_ft
"""

from __future__ import annotations

import argparse
import copy
import math
import shutil
import sys
import time
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

PACKAGE_ROOT = Path(__file__).resolve().parent
for _path in (str(PACKAGE_ROOT), str(PACKAGE_ROOT / "tools")):
    if _path not in sys.path:
        sys.path.insert(0, _path)

import numpy as np
import torch
import torch.nn as nn
from torch.utils.data import DataLoader, Dataset

import presence
from ConvNeXT.image_feature_extractor import (
    IMAGE_FEATURE_DIM,
    MODEL_NAME,
    ConvNextBackbone,
    normalize_pixels,
)
from build_frame_cache import DEFAULT_CACHE_DIR, FRAMES_FILENAME, PIXELS_FILENAME, cache_dir_for
from core import LoCModel, build_model
from dataset import (
    DEFAULT_TEST_DIR,
    DEFAULT_TRAIN_DIR,
    FEATURES_FILENAME,
    LABELS_FILENAME,
    LoCSequenceDataset,
    find_dataset_dirs,
)
from metrics import compute_metrics, format_report, per_video_metrics, predict
from train import DEFAULT_CHECKPOINT, HUBER_BETA

DEFAULT_FT_CHECKPOINT = PACKAGE_ROOT / "checkpoints" / "loc_model_ft.pt"
DEFAULT_EXPORT_DIR = PACKAGE_ROOT / "cache" / "features_ft"

# 2026-11-18 の学習（tools/experiments/20261117_recordings/05_train_mixedval.log）で使った検証動画。
# train.py の既定（名前順で末尾の動画）だと rec_* ばかりになるので、撮影条件を混ぜて選んである。
# 同じ動画で検証すると凍結モデルとの比較がそのままできる
DEFAULT_VAL_VIDEOS = (
    "IMG_7631", "IMG_7632", "IMG_7643", "IMG_7657",
    "rec_20261104_230717", "rec_20261111_223224", "rec_20261116_181117", "rec_20261117_220759",
)


SCRATCH_CNN_CHANNELS = (32, 48, 96, 160, 256)


class SmallCNN(nn.Module):
    """アブレーション用の小型 CNN（事前学習なし・スクラッチ学習）。正規化済み画素 → 256次元。

    Conv3x3(stride 2)-BN-ReLU を5段重ね（224 → 7px）、GAP で 256 次元にする。
    約56万パラメータ（ConvNeXt-Tiny の約 1/50）。動画が40本ほどしかないので、ImageNet の
    事前学習なしで大きなモデルを学習すると人物・部屋を覚えるだけになるため小さくしてある。
    """

    def __init__(self, channels: Sequence[int] = SCRATCH_CNN_CHANNELS, dropout: float = 0.1):
        super().__init__()
        layers: List[nn.Module] = []
        in_ch = 3
        for out_ch in channels:
            layers += [
                nn.Conv2d(in_ch, out_ch, 3, stride=2, padding=1, bias=False),
                nn.BatchNorm2d(out_ch), nn.ReLU(inplace=True),
            ]
            in_ch = out_ch
        self.features = nn.Sequential(*layers)
        self.dropout = nn.Dropout(dropout)
        self.out_dim = in_ch
        for module in self.modules():
            if isinstance(module, nn.Conv2d):
                nn.init.kaiming_normal_(module.weight, mode="fan_out", nonlinearity="relu")

    def forward(self, pixel_values: torch.Tensor) -> torch.Tensor:
        return self.dropout(self.features(pixel_values).mean([-2, -1]))


VIT_MODEL_NAME = "facebook/deit-small-patch16-224"


class ViTBackbone(nn.Module):
    """アブレーション用の ViT（DeiT-Small・ImageNet-1k、約22M）。正規化済み画素 → CLS の 384 次元。

    ConvNeXt-Tiny（約28M・ImageNet-1k・224px）と同規模・同じ事前学習データの素の ViT として選んだ。
    後半 `train_blocks` ブロック（と最後の LayerNorm）だけ学習し、前半は `no_grad` で通す
    （ConvNextBackbone と同じ考え方）。train_blocks=0 で完全に凍結した特徴抽出器になる。

    前処理は DeiT の学習時と同じ「256 に縮めて中央 224 を切り出し・ImageNet 平均/分散」で、
    ConvNeXt 用の画像キャッシュ + normalize_pixels とそのまま一致する
    （HF の preprocessor 設定は既定値の 0.5 正規化になっているので使わない）。
    HF の ViT には drop path（stochastic depth）が無いので、ConvNeXt の drop_path 0.1 に当たる
    正則化は入らない。
    """

    def __init__(self, model=None, train_blocks: int = 6, model_name: str = VIT_MODEL_NAME):
        super().__init__()
        if model is None:
            from transformers import ViTModel

            model = ViTModel.from_pretrained(model_name, add_pooling_layer=False)
        self.model = model
        layers = self.layers
        if not 0 <= train_blocks <= len(layers):
            raise ValueError(f"train_blocks は 0〜{len(layers)}: {train_blocks}")
        self.first_trainable = len(layers) - train_blocks
        self.out_dim = int(self.model.config.hidden_size)
        for param in self.model.parameters():
            param.requires_grad_(False)
        for layer in layers[self.first_trainable:]:
            for param in layer.parameters():
                param.requires_grad_(True)
        if train_blocks > 0:
            for param in self.model.layernorm.parameters():
                param.requires_grad_(True)

    @property
    def layers(self) -> nn.ModuleList:
        # transformers 5 は ViTModel.layers、4 系は ViTModel.encoder.layer
        return self.model.layers if hasattr(self.model, "layers") else self.model.encoder.layer

    def train(self, mode: bool = True):
        super().train(mode)
        self.model.embeddings.eval()
        for layer in self.layers[: self.first_trainable]:
            layer.eval()
        return self

    @staticmethod
    def _run(layer: nn.Module, x: torch.Tensor) -> torch.Tensor:
        out = layer(x)
        return out[0] if isinstance(out, tuple) else out

    def forward(self, pixel_values: torch.Tensor) -> torch.Tensor:
        layers = self.layers
        with torch.no_grad():
            x = self.model.embeddings(pixel_values)
            for layer in layers[: self.first_trainable]:
                x = self._run(layer, x)
        for layer in layers[self.first_trainable:]:
            x = self._run(layer, x)
        # ViTModel.forward と同じ: 最後の LayerNorm → CLS トークン
        return self.model.layernorm(x)[:, 0]


class LoCFinetuneModel(nn.Module):
    """画素列 → ConvNeXt（後半ステージを学習）→ LoCModel。"""

    def __init__(self, backbone: ConvNextBackbone, head: LoCModel, seq_len: int):
        super().__init__()
        self.backbone = backbone
        self.head = head
        self.seq_len = seq_len

    def embed(self, pixels: torch.Tensor) -> torch.Tensor:
        """(N, 3, H, W) の uint8 画素 → (N, 768) の画像特徴。"""
        return self.backbone(normalize_pixels(pixels))

    def windows(self, features: torch.Tensor, hand: torch.Tensor) -> torch.Tensor:
        """チャンクの特徴 (B, L, 768)・手 (B, L, 162) → 各窓の LoC (B, W)。W = L - seq_len + 1。"""
        batch, length = features.shape[:2]
        count = length - self.seq_len + 1
        # unfold は (B, W, D, seq_len) を返すので時間軸を戻す
        img = features.unfold(1, self.seq_len, 1).permute(0, 1, 3, 2)
        hnd = hand.unfold(1, self.seq_len, 1).permute(0, 1, 3, 2)
        out = self.head(img.reshape(batch * count, self.seq_len, -1),
                        hnd.reshape(batch * count, self.seq_len, -1))
        return out.view(batch, count)

    def forward(self, pixels: torch.Tensor, hand: torch.Tensor) -> torch.Tensor:
        """pixels: (B, L, 3, H, W) uint8, hand: (B, L, 162) → (B, W)。"""
        batch, length = pixels.shape[:2]
        features = self.embed(pixels.flatten(0, 1)).view(batch, length, -1)
        return self.windows(features.float(), hand)


def open_pixels(cache_root: Path, dataset: LoCSequenceDataset) -> List[np.ndarray]:
    """データセットの動画ごとに画像キャッシュを memmap で開く（features.npz と並びを照合する）。"""
    arrays = []
    for video_dir, image in zip(dataset.source_dirs, dataset._image):
        cache_dir = cache_dir_for(cache_root, video_dir)
        pixels_path = cache_dir / PIXELS_FILENAME
        if not pixels_path.exists():
            raise FileNotFoundError(
                f"画像キャッシュがありません: {pixels_path}（tools/build_frame_cache.py を先に実行）")
        frames = np.load(video_dir / FEATURES_FILENAME)["frames"]
        if not np.array_equal(np.load(cache_dir / FRAMES_FILENAME), frames):
            raise ValueError(f"キャッシュのフレーム番号が features.npz と一致しません: {cache_dir}")
        pixels = np.load(pixels_path, mmap_mode="r")
        if len(pixels) != len(image):
            raise ValueError(f"キャッシュのフレーム数が features.npz と一致しません: {cache_dir}")
        arrays.append(pixels)
    return arrays


class ChunkDataset(Dataset):
    """連続 seq_len + W - 1 フレームのチャンクを返す（そこから W 本の窓を作る）。

    窓の最終フレームを W 個ずつ区切ってチャンクにし、区切りの位置はエポックごとにずらす
    （`set_epoch`）。動画の端ではチャンクを内側に寄せるので、端の数本の窓は2回使われる。
    ラベルの無い窓（-1・ウォームアップ）は mask=False で返し、損失から外す。
    """

    def __init__(self, base: LoCSequenceDataset, pixels: Sequence[np.ndarray],
                 windows_per_chunk: int = 4, seed: int = 0):
        self.base = base
        self.pixels = pixels
        self.seq_len = base.seq_len
        self.windows_per_chunk = windows_per_chunk
        self.length = self.seq_len + windows_per_chunk - 1
        self.seed = seed
        self.labels: Dict[int, Dict[int, float]] = {}
        for video_index, position, loc in base.samples:
            self.labels.setdefault(video_index, {})[position] = loc
        self.chunks: List[Tuple[int, int]] = []
        self.set_epoch(0)

    def set_epoch(self, epoch: int) -> None:
        rng = np.random.default_rng(self.seed + epoch)
        width = self.windows_per_chunk
        chunks: List[Tuple[int, int]] = []
        for video_index in sorted(self.labels):
            labels = self.labels[video_index]
            first_end = self.seq_len - 1
            last_end = len(self.base._hand[video_index]) - 1
            if last_end - first_end + 1 < width:
                continue  # チャンク1つぶんのフレームも無い動画
            offset = int(rng.integers(width))
            for start in range(first_end - offset, last_end + 1, width):
                start = min(max(start, first_end), last_end - width + 1)
                if any(end in labels for end in range(start, start + width)):
                    chunks.append((video_index, start))
        self.chunks = chunks

    def __len__(self) -> int:
        return len(self.chunks)

    def __getitem__(self, index: int):
        video_index, first_end = self.chunks[index]
        begin = first_end - self.seq_len + 1
        stop = first_end + self.windows_per_chunk
        pixels = torch.from_numpy(np.array(self.pixels[video_index][begin:stop]))
        hand = torch.from_numpy(self.base._hand[video_index][begin:stop])
        labels = self.labels[video_index]
        values = [labels.get(end) for end in range(first_end, stop)]
        mask = torch.tensor([v is not None for v in values])
        target = torch.tensor([0.0 if v is None else v for v in values], dtype=torch.float32)
        return pixels, hand, target, mask


def build_augment():
    """チャンク（L, 3, H, W）全体に同じパラメータでかける拡張。"""
    from torchvision.transforms import v2

    return v2.Compose([
        # 撮影距離・画角のずれ（スマホの置き方）を想定した軽い拡大と平行移動
        v2.RandomResizedCrop(224, scale=(0.7, 1.0), ratio=(0.85, 1.18), antialias=True),
        # 部屋の明るさ・カメラの露出の違い
        v2.ColorJitter(brightness=0.3, contrast=0.3, saturation=0.3),
    ])


@torch.no_grad()
def embed_videos(model: LoCFinetuneModel, pixels: Sequence[np.ndarray], device: torch.device,
                 batch_size: int = 128) -> List[np.ndarray]:
    """動画ごとに全フレームの画像特徴 (N, 768) を出す（推論と同じ fp32・拡張なし）。"""
    model.eval()
    outputs = []
    for array in pixels:
        chunks = []
        for start in range(0, len(array), batch_size):
            batch = torch.from_numpy(np.array(array[start:start + batch_size]))
            chunks.append(model.embed(batch.to(device, non_blocking=True)).float().cpu().numpy())
        outputs.append(np.concatenate(chunks) if chunks else np.zeros((0, IMAGE_FEATURE_DIM), np.float32))
    return outputs


def with_image_features(dataset: LoCSequenceDataset, features: List[np.ndarray]) -> LoCSequenceDataset:
    """画像特徴だけを差し替えたデータセットのコピー（窓・ラベルはそのまま）。"""
    swapped = copy.copy(dataset)
    swapped._image = [f.astype(np.float32) for f in features]
    return swapped


def evaluate_windows(head: nn.Module, dataset: LoCSequenceDataset, device: torch.device,
                     criterion: nn.Module) -> Tuple[float, float, Dict[str, np.ndarray]]:
    """(Huber 損失, MAE, predict の結果) を返す。"""
    head.eval()
    with torch.no_grad():
        result = predict(head, dataset, device)
        pred = torch.from_numpy(result["pred"]).float()
        true = torch.from_numpy(result["true"]).float()
        loss = float(criterion(pred, true))
    return loss, float(np.abs(result["pred"] - result["true"]).mean()), result


def export_features(model: LoCFinetuneModel, roots: Sequence[Path], cache_root: Path,
                    export_root: Path, device: torch.device) -> None:
    """ファインチューニング済みの ConvNeXt で features.npz を出し直す（ラベルも一緒に置く）。"""
    for root in roots:
        for video_dir in find_dataset_dirs(root):
            data = np.load(video_dir / FEATURES_FILENAME)
            cache_dir = cache_dir_for(cache_root, video_dir)
            if not np.array_equal(np.load(cache_dir / FRAMES_FILENAME), data["frames"]):
                raise ValueError(f"キャッシュのフレーム番号が features.npz と一致しません: {cache_dir}")
            pixels = np.load(cache_dir / PIXELS_FILENAME, mmap_mode="r")
            image = embed_videos(model, [pixels], device)[0]
            out_dir = cache_dir_for(export_root, video_dir)
            out_dir.mkdir(parents=True, exist_ok=True)
            np.savez(out_dir / FEATURES_FILENAME, frames=data["frames"], image=image, hand=data["hand"])
            for name in (LABELS_FILENAME, presence.ATTRIBUTES_FILENAME):
                if (video_dir / name).exists():
                    shutil.copyfile(video_dir / name, out_dir / name)


def summarize_presence(model: presence.PresenceClassifier,
                       videos: Sequence[Tuple[str, np.ndarray, np.ndarray]], threshold: float) -> str:
    m = presence.evaluate(model, np.concatenate([v[1] for v in videos]),
                          np.concatenate([v[2] for v in videos]), threshold)
    return (f"acc={m['accuracy']:.3f} 不在の検出率={m['absent_recall']:.3f} "
            f"在席→不在の誤り={m['present_as_absent']:.3f} (n={m['n']}, 不在={m['n_absent']})")


def cosine_lr(step: int, total: int, warmup: int) -> float:
    if step < warmup:
        return (step + 1) / warmup
    progress = (step - warmup) / max(1, total - warmup)
    return 0.5 * (1.0 + math.cos(math.pi * min(1.0, progress)))


def finetune(
    data_root: Path = DEFAULT_TRAIN_DIR,
    test_root: Optional[Path] = DEFAULT_TEST_DIR,
    cache_root: Path = DEFAULT_CACHE_DIR,
    export_root: Path = DEFAULT_EXPORT_DIR,
    init_checkpoint: Path = DEFAULT_CHECKPOINT,
    checkpoint_path: Path = DEFAULT_FT_CHECKPOINT,
    val_videos: Sequence[str] = DEFAULT_VAL_VIDEOS,
    train_stages: int = 2,
    epochs: int = 8,
    batch_size: int = 8,
    windows_per_chunk: int = 4,
    backbone_lr: float = 2e-5,
    head_lr: float = 2e-4,
    backbone_weight_decay: float = 0.05,
    head_weight_decay: float = 1e-4,
    drop_path_rate: float = 0.1,
    augment: bool = True,
    num_workers: int = 6,
    seed: int = 0,
    device: Optional[str] = None,
    backbone_kind: str = "convnext",
    init_features_root: Optional[Path] = None,
) -> Dict[str, object]:
    """backbone_kind="convnext": init のヘッドから ConvNeXt の後半を学習する（既定）。
    "scratch_cnn": ConvNeXt の代わりに SmallCNN を使い、CNN もヘッドもランダム初期化から学習する
    （アブレーション用。init からは seq_len などの設定だけを読む）。
    "vit": ConvNeXt の代わりに DeiT-Small（ViTBackbone）の後半 train_stages ブロックを学習する
    （アブレーション用）。init は凍結 DeiT 特徴で train.py が学習したヘッド。

    init_features_root: init のヘッドが学習に使った凍結特徴の書き出し先（<root>/test を持つ）。
    test で凍結モデルと比べるときに使う。None なら datasets/ の凍結 ConvNeXt 特徴。
    """
    if backbone_kind not in ("convnext", "scratch_cnn", "vit"):
        raise ValueError(f"backbone_kind は convnext / scratch_cnn / vit: {backbone_kind!r}")
    scratch = backbone_kind == "scratch_cnn"
    vit = backbone_kind == "vit"
    torch.manual_seed(seed)
    np.random.seed(seed)
    torch_device = torch.device(device) if device else torch.device(
        "cuda" if torch.cuda.is_available() else "cpu")

    init = torch.load(init_checkpoint, map_location="cpu")
    if "convnext_state_dict" in init:
        raise ValueError(f"--init には凍結 ConvNeXt で学習したチェックポイントを渡してください: {init_checkpoint}")
    seq_len = int(init.get("seq_len", 12))
    label_smooth = int(init.get("label_smooth", 1))
    dropout = float(init.get("dropout", 0.2))
    init_img_dim = int(init.get("img_dim", IMAGE_FEATURE_DIM))

    common = dict(seq_len=seq_len, split="video", val_videos=list(val_videos), label_smooth=label_smooth)
    train_set = LoCSequenceDataset(data_root, subset="train", **common)
    val_set = LoCSequenceDataset(data_root, subset="val", **common)
    train_mean = float(train_set.label_values().mean())
    baseline_mae = float(np.abs(val_set.label_values() - train_mean).mean())
    train_pixels = open_pixels(cache_root, train_set)
    val_pixels = open_pixels(cache_root, val_set)

    chunks = ChunkDataset(train_set, train_pixels, windows_per_chunk=windows_per_chunk, seed=seed)
    print(f"train: {len(train_set)} 窓 / {len(chunks)} チャンク（{chunks.length} フレーム・窓 {windows_per_chunk} 本）"
          f" / val: {len(val_set)} 窓 {val_set.val_video_names}")
    print(f"backbone={backbone_kind} seq_len={seq_len} label_smooth={label_smooth} train_stages={train_stages} "
          f"backbone_lr={backbone_lr} head_lr={head_lr} epochs={epochs} batch={batch_size} "
          f"augment={augment} device={torch_device}")
    print(f"学習ラベル平均={train_mean:.3f} / 平均を出すだけの baseline_MAE={baseline_mae:.3f}", flush=True)

    if scratch:
        backbone = SmallCNN()
        head = build_model(dropout=dropout, img_dim=backbone.out_dim)
    elif vit:
        backbone = ViTBackbone(train_blocks=train_stages)
        if init_img_dim != backbone.out_dim:
            raise ValueError(f"--init のヘッドは {init_img_dim} 次元の画像特徴で学習されています"
                             f"（DeiT は {backbone.out_dim} 次元）。凍結 DeiT 特徴で学習したものを渡してください")
        head = build_model(dropout=dropout, img_dim=init_img_dim)
        head.load_state_dict(init["model_state_dict"])
    else:
        head = build_model(dropout=dropout)
        head.load_state_dict(init["model_state_dict"])
        backbone = ConvNextBackbone(train_stages=train_stages, drop_path_rate=drop_path_rate)
    model = LoCFinetuneModel(backbone, head, seq_len).to(torch_device)

    backbone_params = [p for p in model.backbone.parameters() if p.requires_grad]
    optimizer = torch.optim.AdamW([
        {"params": backbone_params, "lr": backbone_lr, "weight_decay": backbone_weight_decay},
        {"params": list(model.head.parameters()), "lr": head_lr, "weight_decay": head_weight_decay},
    ])
    steps_per_epoch = math.ceil(len(chunks) / batch_size)
    total_steps = steps_per_epoch * epochs
    warmup = max(1, int(0.05 * total_steps))
    scheduler = torch.optim.lr_scheduler.LambdaLR(
        optimizer, lambda step: cosine_lr(step, total_steps, warmup))
    print(f"学習するパラメータ: backbone {sum(p.numel() for p in backbone_params):,} / "
          f"head {sum(p.numel() for p in model.head.parameters()):,}"
          f" / {steps_per_epoch} step/epoch", flush=True)

    criterion = nn.SmoothL1Loss(beta=HUBER_BETA)
    window_criterion = nn.SmoothL1Loss(beta=HUBER_BETA, reduction="none")
    augmenter = build_augment() if augment else None
    use_amp = torch_device.type == "cuda"

    def validate() -> Tuple[float, float]:
        features = embed_videos(model, val_pixels, torch_device)
        loss, mae, _ = evaluate_windows(model.head, with_image_features(val_set, features),
                                        torch_device, criterion)
        return loss, mae

    val_loss, val_mae = validate()
    print(f"Epoch [0/{epochs}]（{'初期化直後' if scratch else '凍結モデルのまま'}） val_loss={val_loss:.4f} val_MAE={val_mae:.3f}", flush=True)
    best = {"epoch": 0, "val_loss": val_loss, "val_mae": val_mae, "train_mae": float("nan")}
    best_state = {k: v.detach().cpu().clone() for k, v in model.state_dict().items()}

    for epoch in range(1, epochs + 1):
        chunks.set_epoch(epoch)
        loader = DataLoader(chunks, batch_size=batch_size, shuffle=True, num_workers=num_workers,
                            pin_memory=use_amp, drop_last=True, persistent_workers=False)
        model.train()
        started = time.time()
        total_loss = total_abs = total_n = 0.0
        for pixels, hand, target, mask in loader:
            pixels = pixels.to(torch_device, non_blocking=True)
            hand = hand.to(torch_device, non_blocking=True)
            target = target.to(torch_device, non_blocking=True)
            mask = mask.to(torch_device, non_blocking=True)
            if augmenter is not None:
                pixels = torch.stack([augmenter(chunk) for chunk in pixels])

            batch, length = pixels.shape[:2]
            with torch.autocast(device_type=torch_device.type, dtype=torch.bfloat16, enabled=use_amp):
                features = model.embed(pixels.flatten(0, 1))
            # LSTM とヘッドは fp32 で回す（sigmoid*100 の出力を bf16 にすると 0.5 点刻みになる）
            prediction = model.windows(features.float().view(batch, length, -1), hand)
            per_window = window_criterion(prediction, target)
            weight = mask.float()
            loss = (per_window * weight).sum() / weight.sum().clamp(min=1.0)

            optimizer.zero_grad(set_to_none=True)
            loss.backward()
            torch.nn.utils.clip_grad_norm_(model.parameters(), 5.0)
            optimizer.step()
            scheduler.step()

            n = float(weight.sum())
            total_loss += loss.item() * n
            total_abs += ((prediction.detach() - target).abs() * weight).sum().item()
            total_n += n

        train_loss, train_mae = total_loss / max(total_n, 1), total_abs / max(total_n, 1)
        val_loss, val_mae = validate()
        marker = ""
        if val_loss < best["val_loss"]:
            best = {"epoch": epoch, "val_loss": val_loss, "val_mae": val_mae, "train_mae": train_mae}
            best_state = {k: v.detach().cpu().clone() for k, v in model.state_dict().items()}
            marker = " *"
        print(f"Epoch [{epoch}/{epochs}] train_loss={train_loss:.4f} train_MAE={train_mae:.3f} "
              f"val_loss={val_loss:.4f} val_MAE={val_mae:.3f} ({time.time() - started:.0f}s){marker}",
              flush=True)

    print(f"best: epoch {best['epoch']} val_loss={best['val_loss']:.4f} val_MAE={best['val_mae']:.3f} "
          f"baseline_MAE={baseline_mae:.3f}", flush=True)
    model.load_state_dict(best_state)
    model.eval()

    # 1) 全動画の特徴をファインチューニング後の ConvNeXt で出し直す
    roots = [Path(data_root)] + ([Path(test_root)] if test_root is not None else [])
    export_features(model, roots, cache_root, Path(export_root), torch_device)
    # cache_dir_for と同じく <export_root>/<train|test>/<動画名> に置かれる
    export_train = Path(export_root) / Path(data_root).name
    export_test = Path(export_root) / Path(test_root).name if test_root is not None else None
    print(f"特徴を書き出しました: {export_root}", flush=True)

    metrics: Dict[str, object] = {"best": best, "baseline_mae": baseline_mae}

    # 2) test を1度だけ評価する（凍結モデルの成績も同じ窓・ラベルで並べる）
    if export_test is not None:
        frozen_root = Path(init_features_root) / Path(test_root).name if init_features_root else test_root
        frozen_test = LoCSequenceDataset(frozen_root, seq_len=seq_len, subset="all", label_smooth=label_smooth)
        frozen_head = build_model(dropout=dropout, img_dim=init_img_dim).to(torch_device)
        frozen_head.load_state_dict(init["model_state_dict"])
        frozen_result = predict(frozen_head.eval(), frozen_test, torch_device)
        frozen_metrics = compute_metrics(frozen_result["pred"], frozen_result["true"], train_mean)

        ft_test = LoCSequenceDataset(export_test, seq_len=seq_len, subset="all", label_smooth=label_smooth)
        result = predict(model.head, ft_test, torch_device)
        test_metrics = compute_metrics(result["pred"], result["true"], train_mean)
        metrics["test"] = test_metrics
        metrics["test_frozen"] = frozen_metrics
        print()
        print(format_report(test_metrics, title=f"test（ファインチューニング後, {Path(test_root)}）",
                            per_video=per_video_metrics(result, train_mean)))
        print()
        keys = ("mae", "rmse", "r2", "pearson", "acc", "acc_tol", "macro_f1")
        print("test の比較    " + "  ".join(f"{k:>13}" for k in keys))
        for label, m in (("凍結（--init）", frozen_metrics), ("ファインチューニング", test_metrics)):
            print(f"{label:<12}" + "  ".join(
                f"{m[k]:>13.3f}" if isinstance(m.get(k), (int, float)) else f"{'-':>13}" for k in keys))

    # 3) 在席判定器を新しい特徴で学習し直す
    threshold = 0.5
    presence_state = None
    presence_train = presence.load_samples([export_train])
    if presence_train:
        presence_model = presence.fit(np.concatenate([v[1] for v in presence_train]),
                                      np.concatenate([v[2] for v in presence_train]))
        presence_state = presence_model.state_dict()
        print(f"\n在席判定器を学習し直しました（{len(presence_train)} 本）")
        if export_test is not None:
            presence_test = presence.load_samples([export_test])
            if presence_test:
                print(f"  test（ファインチューニング後の特徴）: "
                      f"{summarize_presence(presence_model, presence_test, threshold)}")
                old_path = presence.DEFAULT_PRESENCE_CHECKPOINT
                if old_path.exists() and not vit:  # 現行の presence.pt は凍結 ConvNeXt 特徴（768次元）用
                    old = torch.load(old_path, map_location="cpu")
                    old_model = presence.PresenceClassifier()
                    old_model.load_state_dict(old["model_state_dict"])
                    old_test = presence.load_samples([test_root])
                    print(f"  test（凍結特徴 + 現行の presence.pt）: "
                          f"{summarize_presence(old_model.eval(), old_test, float(old.get('threshold', 0.5)))}")

    checkpoint_path = Path(checkpoint_path)
    checkpoint_path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "model_state_dict": model.head.state_dict(),
        "backbone_kind": backbone_kind,
        "train_stages": train_stages,
        "seq_len": seq_len,
        "dropout": dropout,
        "split": "video",
        "val_videos": list(val_videos),
        "label_smooth": label_smooth,
        "epoch": best["epoch"],
        "score": best["val_loss"],
        "train_mean": train_mean,
        "init_checkpoint": str(init_checkpoint),
    }
    if scratch:
        # infer.py は ConvNeXt 前提なので、このチェックポイントは評価（アブレーション）専用
        payload["cnn_state_dict"] = model.backbone.state_dict()
        payload["cnn_channels"] = list(SCRATCH_CNN_CHANNELS)
    elif vit:
        # infer.py は ConvNeXt 前提なので、このチェックポイントも評価（アブレーション）専用
        payload["vit_state_dict"] = model.backbone.model.state_dict()
        payload["vit_model_name"] = VIT_MODEL_NAME
        payload["img_dim"] = model.backbone.out_dim
    else:
        payload["convnext_state_dict"] = model.backbone.model.state_dict()
        payload["convnext_model_name"] = MODEL_NAME
    if presence_state is not None:
        payload["presence_state_dict"] = presence_state
        payload["presence_threshold"] = threshold
    torch.save(payload, checkpoint_path)
    print(f"\ncheckpoint: {checkpoint_path}")
    return metrics


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="ConvNeXt の後半ステージまで含めて LoCModel をファインチューニングする")
    parser.add_argument("data", nargs="?", default=str(DEFAULT_TRAIN_DIR))
    parser.add_argument("--test", default=str(DEFAULT_TEST_DIR))
    parser.add_argument("--no-test", action="store_true")
    parser.add_argument("--cache-dir", default=str(DEFAULT_CACHE_DIR),
                        help="tools/build_frame_cache.py の --cache-dir と同じ場所")
    parser.add_argument("--export-dir", default=str(DEFAULT_EXPORT_DIR),
                        help="ファインチューニング後の features.npz を書き出す場所")
    parser.add_argument("--init", default=str(DEFAULT_CHECKPOINT),
                        help="ヘッドの初期値にする凍結モデルのチェックポイント")
    parser.add_argument("--checkpoint", default=str(DEFAULT_FT_CHECKPOINT))
    parser.add_argument("--val-videos", default=",".join(DEFAULT_VAL_VIDEOS))
    parser.add_argument("--train-stages", type=int, default=2, help="学習する ConvNeXt の後半ステージ数（0〜4）")
    parser.add_argument("--epochs", type=int, default=8)
    parser.add_argument("--batch-size", type=int, default=8, help="1ステップのチャンク数")
    parser.add_argument("--windows-per-chunk", type=int, default=4)
    parser.add_argument("--backbone-lr", type=float, default=2e-5)
    parser.add_argument("--head-lr", type=float, default=2e-4)
    parser.add_argument("--backbone-weight-decay", type=float, default=0.05)
    parser.add_argument("--head-weight-decay", type=float, default=1e-4)
    parser.add_argument("--drop-path", type=float, default=0.1)
    parser.add_argument("--no-augment", action="store_true")
    parser.add_argument("--workers", type=int, default=6)
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--device", default=None)
    parser.add_argument("--backbone", choices=("convnext", "scratch_cnn", "vit"), default="convnext",
                        help="scratch_cnn: ConvNeXt を小型 CNN に置き換えてスクラッチ学習する / "
                             "vit: DeiT-Small の後半 --train-stages ブロックを学習する（どちらもアブレーション用）")
    parser.add_argument("--init-features", default=None,
                        help="--init が学習に使った凍結特徴の書き出し先（test の凍結モデル比較に使う。vit で指定）")
    args = parser.parse_args(argv)

    finetune(
        data_root=Path(args.data).expanduser().resolve(),
        test_root=None if args.no_test else Path(args.test).expanduser().resolve(),
        cache_root=Path(args.cache_dir).expanduser().resolve(),
        export_root=Path(args.export_dir).expanduser().resolve(),
        init_checkpoint=Path(args.init),
        checkpoint_path=Path(args.checkpoint),
        val_videos=[v for v in args.val_videos.split(",") if v],
        train_stages=args.train_stages,
        epochs=args.epochs,
        batch_size=args.batch_size,
        windows_per_chunk=args.windows_per_chunk,
        backbone_lr=args.backbone_lr,
        head_lr=args.head_lr,
        backbone_weight_decay=args.backbone_weight_decay,
        head_weight_decay=args.head_weight_decay,
        drop_path_rate=args.drop_path,
        augment=not args.no_augment,
        num_workers=args.workers,
        seed=args.seed,
        device=args.device,
        backbone_kind=args.backbone,
        init_features_root=Path(args.init_features).expanduser().resolve() if args.init_features else None,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
