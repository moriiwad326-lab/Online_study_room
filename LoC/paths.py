"""LoC/ 配下のデータ・重みの置き場所をまとめる。

各モジュールが `__file__` から組み立てると、ファイルを移したときに読み書き先が黙って変わるので、
ここだけで決める。
"""

from __future__ import annotations

from pathlib import Path

LOC_ROOT = Path(__file__).resolve().parent
REPO_ROOT = LOC_ROOT.parent

CHECKPOINTS_DIR = LOC_ROOT / "checkpoints"
DEFAULT_CHECKPOINT = CHECKPOINTS_DIR / "loc_model.pt"
DEFAULT_FT_CHECKPOINT = CHECKPOINTS_DIR / "loc_model_ft.pt"
DEFAULT_PRESENCE_CHECKPOINT = CHECKPOINTS_DIR / "presence.pt"

# train/ は学習（とその中での検証）にだけ使い、test/ は最終評価にだけ使う
DATASETS_ROOT = LOC_ROOT / "datasets"
DEFAULT_TRAIN_DIR = DATASETS_ROOT / "train"
DEFAULT_TEST_DIR = DATASETS_ROOT / "test"

DEFAULT_EXPORT_DIR = LOC_ROOT / "cache" / "features_ft"
DEFAULT_RECORD_ROOT = LOC_ROOT / "recordings"
DEFAULT_STATIC_DIR = REPO_ROOT / "static"
