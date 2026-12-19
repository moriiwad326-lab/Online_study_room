#!/bin/bash
# 本番に採用するファインチューニング済みモデル（既定 checkpoints/loc_model_ft.pt）を LoCEngine が読めて、書き出した特徴と同じ値・在席判定器同梱になるかを確かめる
set -e
LOC=/mnt/c/Users/morii/develop/Online_Study_Room/LoC
PY=~/develop/Online_Study_Room/.venv/bin/python
CKPT=${CKPT:-$LOC/checkpoints/loc_model_ft.pt}
V=rec_20261117_220759
cd $LOC
$PY - "$CKPT" <<'PYEOF'
import sys, torch
c = torch.load(sys.argv[1], map_location="cpu")
print({k: v for k, v in c.items() if not k.endswith("state_dict")})
print("keys:", sorted(k for k in c if k.endswith("state_dict")))
PYEOF
$PY tools/experiments/20261121_finetune/check_infer.py $CKPT datasets/train/$V ${FEAT:-~/loc_cache/features_ft}/train/$V 2>&1 \
  | grep -v -E 'HF_TOKEN|use_fast|Loading weights|LOAD REPORT|classifier\.|^Key|^-+\+|^Notes|UNEXPECTED'
