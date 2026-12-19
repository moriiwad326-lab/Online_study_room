#!/bin/bash
# WSL の本番チェックアウトで、既定のチェックポイント（checkpoints/loc_model.pt）を LoCEngine が読めるか・テストが通るかを確かめる
set -e
REPO=~/develop/Online_Study_Room
PY=$REPO/.venv/bin/python
cd $REPO/LoC
$PY - <<'PYEOF' 2>&1 | grep -v -E 'HF_TOKEN|use_fast|Loading weights|LOAD REPORT|classifier\.|^Key|^-+\+|^Notes|UNEXPECTED|EGL|gl_context'
import sys, numpy as np, cv2
sys.path.insert(0, ".")
from inference.infer import LoCEngine
engine = LoCEngine()
print("device:", engine.device, "/ ConvNeXt fine-tuned:", engine.image_extractor is not None,
      "/ presence:", "同梱" if engine.presence is not None else "なし")
frames = sorted((p for p in __import__("pathlib").Path("/mnt/c/Users/morii/develop/Online_Study_Room/LoC/datasets/train/rec_20261117_220759").glob("*.jpg")),
                key=lambda p: int(p.stem))[:14]
session = engine.new_session()
out = [session.push(cv2.imread(str(p))) for p in frames]
print("LoC:", [None if o is None else round(o, 1) for o in out[-3:]])
PYEOF
$PY -m pytest -q tests 2>&1 | tail -2
