#!/bin/bash
# アブレーション用の変更（core.py の use_image/use_hand、finetune.py の SmallCNN）の動作確認
set -e
LOC=/mnt/c/Users/morii/develop/Online_Study_Room/LoC
PY=~/develop/Online_Study_Room/.venv/bin/python
cd $LOC
$PY - <<'PYEOF'
import torch, sys
sys.path.insert(0, ".")
from training.finetune import SmallCNN
m = SmallCNN()
print("SmallCNN params:", sum(p.numel() for p in m.parameters()), m(torch.randn(2, 3, 224, 224)).shape)
from models.core import build_model
for kw in (dict(), dict(use_image=False), dict(use_hand=False)):
    print(kw, build_model(**kw)(torch.randn(2, 1, 768), torch.randn(2, 1, 162)).shape)
PYEOF
$PY -m pytest -q tests 2>&1 | tail -5
