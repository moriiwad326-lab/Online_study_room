#!/bin/bash
# finetune.py が最後（特徴の書き出し・test 評価・在席判定器・保存）まで通るかを小さなデータで確かめる
set -e
D=/mnt/c/Users/morii/develop/Online_Study_Room/LoC
S=~/ft_smoke; rm -rf $S; mkdir -p $S/train $S/test
for v in IMG_7411 rec_20261117_220759 202606141116; do ln -s "$D/datasets/train/$v" $S/train/$v; done
ln -s "$D/datasets/test/rec_20261115_211225" $S/test/rec_20261115_211225
cd $D
~/develop/Online_Study_Room/.venv/bin/python -u training/finetune.py $S/train --test $S/test --cache-dir ~/loc_cache/frames \
  --export-dir $S/export --checkpoint $S/ft.pt --val-videos rec_20261117_220759 --epochs 1 2>&1 \
  | grep -v -E 'HF_TOKEN|use_fast|Loading weights|LOAD REPORT|classifier\.|^Key|^-+\+|^Notes|UNEXPECTED'
ls -la $S/ft.pt; ls $S/export/*
