#!/bin/bash
# LoC 複合AIのアブレーション（対照実験）を各条件 3 シードで回す。WSL の CUDA venv で実行する。
#
#   full      : 現行構成（凍結 ConvNeXt + MediaPipe 手特徴 + LSTM seq_len=12）
#   no_image  : ConvNeXt 特徴を外す（手特徴 + LSTM）
#   no_hand   : MediaPipe 手特徴を外す（ConvNeXt 特徴 + LSTM）
#   seq1      : LSTM に過去フレームを入れない（seq_len=1、現在の1フレームのみ）
#   finetune  : ConvNeXt の stage 3・4 をファインチューニング（同じシードの full から初期化）
#   scratch   : ConvNeXt を小型 CNN（約56万パラメータ）に置き換えてスクラッチ学習
#   vit_frozen   : 凍結 ConvNeXt-Tiny を凍結 DeiT-Small（ViT・約22M・ImageNet-1k、CLS 384次元）に置き換える
#                  （export_vit_features.py で特徴を書き出し、full と同じ train.py の設定で学習）
#   vit_finetune : DeiT-Small の後半 6/12 ブロックをファインチューニング（同じシードの vit_frozen から初期化、
#                  学習率・エポック・拡張は finetune と同じ）
#
# どの条件も test（datasets/test、14本・6128窓）と検証動画（VAL）は同じ。窓とラベルは
# seq_len=1 と 12 で完全に一致することを check_windows.py で確認済み。
set -eo pipefail
LOC=/mnt/c/Users/morii/develop/Online_Study_Room/LoC
PY=~/develop/Online_Study_Room/.venv/bin/python
OUT=$LOC/tools/experiments/20261128_ablation
WORK=~/ablation_20261128          # チェックポイントと書き出した特徴（大きいので WSL 側に置く）
CACHE=~/loc_cache/frames
FILTER='HF_TOKEN|use_fast|Loading weights|LOAD REPORT|classifier\.|^Key|^-+\+|^Notes|UNEXPECTED'
VAL=IMG_7631,IMG_7632,IMG_7643,IMG_7657,rec_20261104_230717,rec_20261111_223224,rec_20261116_181117,rec_20261117_220759
COMMON="--split video --label-smooth 5 --epochs 50 --val-videos $VAL"
SEEDS=${SEEDS:-"0 1 2"}
CONDS=${CONDS:-"full no_image no_hand seq1 finetune scratch"}

cd $LOC
mkdir -p $WORK/ckpt $OUT/runs

run() {  # run <名前> <コマンド...>  ログは runs/<名前>.log。既に完了したものは飛ばす
  local name=$1; shift
  if [ -f "$OUT/runs/$name.done" ]; then echo "== skip $name (done)"; return; fi
  echo "== $name  $(date '+%F %T')"
  "$@" 2>&1 | grep -v -E "$FILTER" > "$OUT/runs/$name.log"
  touch "$OUT/runs/$name.done"
  grep -E "^best|^MAE=|^ACC" "$OUT/runs/$name.log" || true
}

for cond in $CONDS; do
  for seed in $SEEDS; do
    name=${cond}_s${seed}
    ckpt=$WORK/ckpt/$name.pt
    case $cond in
      full)     run $name $PY -u training/train.py $COMMON --seed $seed --checkpoint $ckpt ;;
      no_image) run $name $PY -u training/train.py $COMMON --seed $seed --checkpoint $ckpt --no-image ;;
      no_hand)  run $name $PY -u training/train.py $COMMON --seed $seed --checkpoint $ckpt --no-hand ;;
      seq1)     run $name $PY -u training/train.py $COMMON --seed $seed --checkpoint $ckpt --seq-len 1 ;;
      finetune) run $name $PY -u training/finetune.py --cache-dir $CACHE --export-dir $WORK/feat_$name \
                  --init $WORK/ckpt/full_s${seed}.pt --checkpoint $ckpt --val-videos $VAL --seed $seed ;;
      vit_frozen)
                if [ ! -f $WORK/feat_vit_frozen/.done ]; then
                  echo "== export DeiT-Small features  $(date '+%F %T')"
                  $PY -u $OUT/export_vit_features.py --cache-dir $CACHE --export-dir $WORK/feat_vit_frozen \
                    2>&1 | grep -v -E "$FILTER" > $OUT/runs/vit_frozen_export.log
                  touch $WORK/feat_vit_frozen/.done
                fi
                run $name $PY -u training/train.py $WORK/feat_vit_frozen/train --test $WORK/feat_vit_frozen/test \
                  $COMMON --seed $seed --checkpoint $ckpt ;;
      vit_finetune) run $name $PY -u training/finetune.py --backbone vit --train-stages 6 --cache-dir $CACHE \
                  --export-dir $WORK/feat_$name --init $WORK/ckpt/vit_frozen_s${seed}.pt \
                  --init-features $WORK/feat_vit_frozen --checkpoint $ckpt --val-videos $VAL --seed $seed ;;
      scratch)  run $name $PY -u training/finetune.py --backbone scratch_cnn --cache-dir $CACHE \
                  --export-dir $WORK/feat_$name --init $WORK/ckpt/full_s${seed}.pt --checkpoint $ckpt \
                  --val-videos $VAL --seed $seed --epochs 20 --backbone-lr 1e-3 --head-lr 1e-3 \
                  --backbone-weight-decay 0.01 ;;
    esac
  done
done
echo "== all done $(date '+%F %T')"
