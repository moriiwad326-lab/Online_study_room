#!/bin/bash
# finetune.py --backbone scratch_cnn が最後まで通るかを小さなデータで確かめる（tools/experiments/20261121_finetune/smoke.sh と同じ構成）
set -e
D=/mnt/c/Users/morii/develop/Online_Study_Room/LoC
S=~/ft_smoke_scratch; rm -rf $S; mkdir -p $S/train $S/test
for v in IMG_7411 rec_20261117_220759 202606141116; do ln -s "$D/datasets/train/$v" $S/train/$v; done
ln -s "$D/datasets/test/rec_20261115_211225" $S/test/rec_20261115_211225
cd $D
PY=~/develop/Online_Study_Room/.venv/bin/python
$PY -u training/finetune.py $S/train --test $S/test --cache-dir ~/loc_cache/frames --backbone scratch_cnn \
  --export-dir $S/export --checkpoint $S/scratch.pt --val-videos rec_20261117_220759 --epochs 1 \
  --backbone-lr 1e-3 --head-lr 1e-3 2>&1 | grep -v -E 'HF_TOKEN|use_fast|Loading weights|LOAD REPORT|classifier\.|^Key|^-+\+|^Notes|UNEXPECTED'
$PY training/evaluate.py --checkpoint $S/scratch.pt --test $S/export/test --train $S/train 2>&1 | head -4
