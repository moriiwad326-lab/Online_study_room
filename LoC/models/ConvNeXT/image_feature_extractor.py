"""ConvNeXt-Tiny を分類ヘッドなしの特徴抽出器として使う（アーキテクチャ ①）。

`tiny_model.py` は ImageNet 1000クラスのロジットを返すデモだが、LoCモデルが必要と
するのは分類結果ではなく **768次元の意味ベクトル** である。ここでは
`ConvNextModel`（分類ヘッドを持たない本体のみ）を freeze した状態でロードし、
BGR画像から768次元ベクトルを取り出す。

LoC 向けにファインチューニングした重み（`finetune.py` が保存する `convnext_state_dict`）を
`state_dict` で渡すと、ImageNet の重みの代わりにそれを使う。学習側は `ConvNextBackbone`
（後半ステージだけ勾配を通す）を使い、前処理は推論と同じ `preprocess_uint8` →
`normalize_pixels` の順に分けて行う（切り出しは事前キャッシュ、正規化は GPU 上）。

CLI:
    python LoC/models/ConvNeXT/image_feature_extractor.py <画像パス> --output feature.npy
"""

from __future__ import annotations

import argparse
from pathlib import Path
from typing import List, Optional, Sequence

import numpy as np

MODEL_NAME = "facebook/convnext-tiny-224"

# ConvNeXt-Tiny の最終ステージのチャンネル数 = プーリング後の特徴次元
IMAGE_FEATURE_DIM = 768

# 画像プロセッサの出力サイズ（shortest_edge=224, crop_pct=0.875 → 256 に縮めて中央 224 を切り出す）
INPUT_SIZE = 224


def load_processor(model_name: str = MODEL_NAME):
    from transformers import AutoImageProcessor

    return AutoImageProcessor.from_pretrained(model_name, use_fast=True)


def preprocess_uint8(processor, images_bgr: Sequence[np.ndarray]):
    """BGR画像列を、推論と同じリサイズ・中央切り出しまで行った (N, 3, 224, 224) uint8 にする。

    正規化（平均・分散）だけを後回しにしたもの。学習用の画像キャッシュはこれを保存し、
    `normalize_pixels` を通すと `processor(images=...)` の出力と同じになる。
    """
    import torch

    # `[:, :, ::-1]` は負のストライドのビューで torch.from_numpy が受け付けないのでコピーする
    rgb_images = [np.ascontiguousarray(image[:, :, ::-1]) for image in images_bgr]
    pixels = processor(images=rgb_images, do_rescale=False, do_normalize=False,
                       return_tensors="pt")["pixel_values"]
    return pixels.round().clamp(0, 255).to(torch.uint8)


def normalize_pixels(pixels, processor_or_stats=None):
    """(…, 3, H, W) の uint8 / 0〜255 の画素を ConvNeXt の入力（ImageNet 正規化）にする。"""
    import torch

    mean = getattr(processor_or_stats, "image_mean", None) or (0.485, 0.456, 0.406)
    std = getattr(processor_or_stats, "image_std", None) or (0.229, 0.224, 0.225)
    mean_t = torch.tensor(mean, device=pixels.device).view(3, 1, 1)
    std_t = torch.tensor(std, device=pixels.device).view(3, 1, 1)
    return (pixels.float() / 255.0 - mean_t) / std_t


def _build_backbone_module(model_name: str, state_dict=None, drop_path_rate: float = 0.0):
    from transformers import ConvNextConfig, ConvNextModel

    if state_dict is None:
        return ConvNextModel.from_pretrained(model_name, drop_path_rate=drop_path_rate)
    # 重みは state_dict で全部上書きするので、ImageNet の重みのダウンロードは要らない
    config = ConvNextConfig.from_pretrained(model_name, drop_path_rate=drop_path_rate)
    model = ConvNextModel(config)
    model.load_state_dict(state_dict)
    return model


try:
    import torch.nn as _nn
except ImportError:  # torch の無い環境でも IMAGE_FEATURE_DIM は参照できるようにする
    _nn = None

if _nn is not None:

    class ConvNextBackbone(_nn.Module):
        """後半 `train_stages` ステージだけ学習する ConvNeXt（正規化済み画素 → 768次元）。

        前半のステージは `no_grad` で通すので活性を保持せず、GPU メモリと計算を節約できる。
        ConvNeXt は BatchNorm を持たない（LayerNorm のみ）ので、凍結部分の train/eval の
        違いは drop path だけで、凍結ステージは常に eval のまま置く。
        """

        def __init__(self, model=None, train_stages: int = 2, model_name: str = MODEL_NAME,
                     drop_path_rate: float = 0.0):
            super().__init__()
            self.model = model if model is not None else _build_backbone_module(
                model_name, drop_path_rate=drop_path_rate)
            num_stages = len(self.model.encoder.stages)
            if not 0 <= train_stages <= num_stages:
                raise ValueError(f"train_stages は 0〜{num_stages}: {train_stages}")
            self.first_trainable = num_stages - train_stages
            for param in self.model.parameters():
                param.requires_grad_(False)
            for stage in self.model.encoder.stages[self.first_trainable:]:
                for param in stage.parameters():
                    param.requires_grad_(True)
            if train_stages > 0:
                # pooler の LayerNorm は最終ステージの直後なので一緒に学習する
                for param in self.model.layernorm.parameters():
                    param.requires_grad_(True)

        def train(self, mode: bool = True):
            super().train(mode)
            self.model.embeddings.eval()
            for stage in self.model.encoder.stages[: self.first_trainable]:
                stage.eval()
            return self

        def forward(self, pixel_values):
            import torch

            stages = self.model.encoder.stages
            with torch.no_grad():
                x = self.model.embeddings(pixel_values)
                for stage in stages[: self.first_trainable]:
                    x = stage(x)
            for stage in stages[self.first_trainable:]:
                x = stage(x)
            # ConvNextModel.forward と同じ: GAP → LayerNorm（= pooler_output）
            return self.model.layernorm(x.mean([-2, -1]))


class ImageFeatureExtractor:
    """ConvNeXt-Tiny（freeze）で画像から768次元特徴ベクトルを返す。

    学習初期は ConvNeXt を凍結して特徴を事前キャッシュする方針のため、
    パラメータは `requires_grad=False`、常に `eval()` で保持する。
    `state_dict` を渡すとファインチューニング済みの重みを読み込む。
    """

    def __init__(
        self,
        model_name: str = MODEL_NAME,
        device: Optional[str] = None,
        state_dict=None,
    ):
        # transformers / torch は重いのでモジュール import 時ではなく生成時に読む
        # （`IMAGE_FEATURE_DIM` だけを参照したい側に読み込みコストを負わせない）
        import torch

        self._torch = torch
        # device 未指定なら GPU を優先する。ConvNeXt の forward がこのモジュール最大の
        # 計算コストなので、既定が CPU のままだと特徴抽出が数倍遅くなる。
        self.device = torch.device(device) if device else torch.device(
            "cuda" if torch.cuda.is_available() else "cpu"
        )
        self.processor = load_processor(model_name)
        self.model = _build_backbone_module(model_name, state_dict=state_dict)
        self.model.eval().to(self.device)
        for param in self.model.parameters():
            param.requires_grad_(False)

    def extract(self, image_bgr: np.ndarray) -> np.ndarray:
        """BGR画像1枚から768次元ベクトルを取得する。"""
        return self.extract_batch([image_bgr])[0]

    def extract_batch(self, images_bgr: Sequence[np.ndarray]) -> np.ndarray:
        """BGR画像のリストから (N, 768) の特徴行列を取得する。"""
        if len(images_bgr) == 0:
            return np.zeros((0, IMAGE_FEATURE_DIM), dtype=np.float32)

        # OpenCV は BGR、画像プロセッサは RGB を期待する。
        # `[:, :, ::-1]` はストライドが負のビューになり torch.from_numpy が受け付けない
        # ため、連続メモリにコピーしてから渡す。
        rgb_images = [np.ascontiguousarray(image[:, :, ::-1]) for image in images_bgr]
        inputs = self.processor(images=rgb_images, return_tensors="pt").to(self.device)

        with self._torch.no_grad():
            outputs = self.model(**inputs)

        # pooler_output: 最終特徴マップの GAP + LayerNorm → (N, 768)
        features = outputs.pooler_output.cpu().numpy().astype(np.float32)
        return features

    def close(self):
        # 明示的な後始末は不要だが HandFeatureExtractor と API を揃えておく
        self.model = None

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        self.close()


def extract_image_features(
    image_bgr: np.ndarray, extractor: Optional[ImageFeatureExtractor] = None
) -> np.ndarray:
    """単発の画像から768次元ベクトルを取得するヘルパー関数。

    `extractor` を渡さない場合は毎回モデルをロードするため、複数枚を処理するときは
    `ImageFeatureExtractor` を1つ生成して使い回すこと。
    """
    if extractor is not None:
        return extractor.extract(image_bgr)

    with ImageFeatureExtractor() as one_shot_extractor:
        return one_shot_extractor.extract(image_bgr)


def main(argv: Optional[List[str]] = None) -> int:
    import cv2

    parser = argparse.ArgumentParser(
        description="ConvNeXt-Tiny（分類ヘッドなし）で画像から768次元特徴を取得"
    )
    parser.add_argument("image", help="入力画像のパス")
    parser.add_argument("--output", help="保存先 npy ファイル（任意）")
    parser.add_argument("--model", default=MODEL_NAME, help="使用するモデル名")
    args = parser.parse_args(argv)

    image_path = Path(args.image)
    if not image_path.exists():
        raise FileNotFoundError(f"画像が見つかりません: {image_path}")

    image_bgr = cv2.imread(str(image_path))
    if image_bgr is None:
        raise ValueError(f"画像を読み込めませんでした: {image_path}")

    with ImageFeatureExtractor(model_name=args.model) as extractor:
        features = extractor.extract(image_bgr)

    print("features shape:", features.shape)
    print("features:", features)

    if args.output:
        output_path = Path(args.output)
        output_path.parent.mkdir(parents=True, exist_ok=True)
        np.save(output_path, features)
        print(f"saved to {output_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
