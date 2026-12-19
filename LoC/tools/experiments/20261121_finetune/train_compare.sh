#!/bin/bash
# 凍結モデルを「旧特徴（横倒しを含む）」と「正立の特徴」で同じ設定で 3 回ずつ学習して比べる。
# 旧特徴は ~/loc_old に、退避した features_pre_upright_20261121.npz を features.npz としてリンクして再現する。
set -eo pipefail
LOC=/mnt/c/Users/morii/develop/Online_Study_Room/LoC
PY=~/develop/Online_Study_Room/.venv/bin/python
OUT=$LOC/tools/experiments/20261121_finetune/train_compare
FILTER='HF_TOKEN|use_fast|Loading weights|LOAD REPORT|classifier\.|^Key|^-+\+|^Notes|UNEXPECTED'
VAL=IMG_7631,IMG_7632,IMG_7643,IMG_7657,rec_20261104_230717,rec_20261111_223224,rec_20261116_181117,rec_20261117_220759
cd $LOC
mkdir -p $OUT
$PY - <<'PYEOF'
import torch
c = torch.load("checkpoints/loc_model.pt", map_location="cpu")
print("loc_model.pt:", {k: v for k, v in c.items() if k != "model_state_dict"})
PYEOF

OLD=~/loc_old; rm -rf $OLD
for split in train test; do
  for d in datasets/$split/*/; do
    name=$(basename "$d"); mkdir -p "$OLD/$split/$name"
    ln -s "$LOC/$d/labels.csv" "$OLD/$split/$name/labels.csv"
    [ -f "$d/attributes.jsonl" ] && ln -s "$LOC/$d/attributes.jsonl" "$OLD/$split/$name/attributes.jsonl"
    if [ -f "$d/features_pre_upright_20261121.npz" ]; then src="$d/features_pre_upright_20261121.npz"; else src="$d/features.npz"; fi
    ln -s "$LOC/$src" "$OLD/$split/$name/features.npz"
  done
done

echo "== 現行の loc_model.pt を正立の test で評価"
$PY training/evaluate.py --checkpoint checkpoints/loc_model.pt 2>&1 | grep -v -E "$FILTER" > $OUT/eval_current_on_upright.log

for run in 1 2 3; do
  for cond in old upright; do
    if [ $cond = old ]; then data=$OLD/train; test=$OLD/test; else data=datasets/train; test=datasets/test; fi
    echo "== $cond run $run"
    $PY training/train.py $data --test $test --split video --label-smooth 5 --epochs 50 --val-videos $VAL \
      --checkpoint checkpoints/compare_${cond}_${run}.pt 2>&1 | grep -v -E "$FILTER" > $OUT/${cond}_${run}.log
    grep -E "^best|^MAE=|^ACC" $OUT/${cond}_${run}.log
  done
done
