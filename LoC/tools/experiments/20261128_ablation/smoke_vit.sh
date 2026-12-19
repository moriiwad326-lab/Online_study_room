#!/bin/bash
# ViT（DeiT-Small）条件の動作確認。凍結 DeiT 特徴の書き出し（本番と共用）→ train.py 1エポック →
# finetune.py --backbone vit を小さなデータで1エポック → evaluate.py まで通るかを見る
set -eo pipefail
D=/mnt/c/Users/morii/develop/Online_Study_Room/LoC
PY=~/develop/Online_Study_Room/.venv/bin/python
WORK=~/ablation_20261128
FILTER='HF_TOKEN|use_fast|Loading weights|LOAD REPORT|classifier\.|^Key|^-+\+|^Notes|UNEXPECTED'
cd $D
if [ ! -f $WORK/feat_vit_frozen/.done ]; then
  $PY -u tools/experiments/20261128_ablation/export_vit_features.py --cache-dir ~/loc_cache/frames \
    --export-dir $WORK/feat_vit_frozen 2>&1 | grep -v -E "$FILTER"
  touch $WORK/feat_vit_frozen/.done
fi
$PY - <<'PYEOF'
import numpy as np, pathlib
p = pathlib.Path("~/ablation_20261128/feat_vit_frozen").expanduser()
dirs = sorted(p.glob("*/*/features.npz"))
d = np.load(dirs[0])
print(len(dirs), "videos", d["image"].shape, d["hand"].shape, "image std", d["image"].std().round(3))
PYEOF
S=~/ft_smoke_vit; rm -rf $S; mkdir -p $S/train $S/test
for v in IMG_7411 rec_20261117_220759 202606141116; do ln -s "$D/datasets/train/$v" $S/train/$v; done
ln -s "$D/datasets/test/rec_20261115_211225" $S/test/rec_20261115_211225
VAL=IMG_7631,IMG_7632,IMG_7643,IMG_7657,rec_20261104_230717,rec_20261111_223224,rec_20261116_181117,rec_20261117_220759
$PY -u training/train.py $WORK/feat_vit_frozen/train --test $WORK/feat_vit_frozen/test --split video --label-smooth 5 \
  --epochs 1 --val-videos $VAL --seed 0 --checkpoint $S/vit_frozen.pt 2>&1 | grep -v -E "$FILTER" | head -8
$PY -u training/finetune.py $S/train --test $S/test --cache-dir ~/loc_cache/frames --backbone vit --train-stages 6 \
  --export-dir $S/export --init $S/vit_frozen.pt --init-features $WORK/feat_vit_frozen \
  --checkpoint $S/vit_ft.pt --val-videos rec_20261117_220759 --epochs 1 2>&1 | grep -v -E "$FILTER"
$PY training/evaluate.py --checkpoint $S/vit_ft.pt --test $S/export/test --train $S/train 2>&1 | head -4
