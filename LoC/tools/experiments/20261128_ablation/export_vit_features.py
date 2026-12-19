"""凍結 DeiT-Small（ImageNet-1k）の CLS 特徴（384次元）で train/ と test/ の features.npz を出し直す。

アブレーション「凍結 ConvNeXt → 凍結 ViT」用。画像は ConvNeXt と同じ 224px キャッシュ
（tools/build_frame_cache.py）を使うので、入力の切り出しは両者で完全に同じになる。
手の特徴・labels.csv・attributes.jsonl は元の datasets/ からそのまま写す（finetune.export_features）。

    python LoC/tools/experiments/20261128_ablation/export_vit_features.py --cache-dir ~/loc_cache/frames \
        --export-dir ~/ablation_20261128/feat_vit_frozen
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

LOC = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(LOC))

import torch

from models.core import build_model
from training.dataset import DEFAULT_TEST_DIR, DEFAULT_TRAIN_DIR
from training.finetune import LoCFinetuneModel, ViTBackbone, export_features


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--cache-dir", required=True)
    parser.add_argument("--export-dir", required=True)
    parser.add_argument("--device", default=None)
    args = parser.parse_args()

    device = torch.device(args.device or ("cuda" if torch.cuda.is_available() else "cpu"))
    backbone = ViTBackbone(train_blocks=0)
    # export_features は LoCFinetuneModel.embed しか使わないので、ヘッドは形だけ
    model = LoCFinetuneModel(backbone, build_model(img_dim=backbone.out_dim), seq_len=12).to(device).eval()
    export_features(model, [DEFAULT_TRAIN_DIR, DEFAULT_TEST_DIR], Path(args.cache_dir).expanduser().resolve(),
                    Path(args.export_dir).expanduser().resolve(), device)
    print(f"書き出しました: {args.export_dir}（{backbone.out_dim} 次元）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
