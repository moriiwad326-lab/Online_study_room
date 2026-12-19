#!/bin/bash
# ファインチューニング済み loc_model_ft.pt を WSL の本番チェックアウトに配置する（再起動は sudo が要るので手動）
set -e
REPO=~/develop/Online_Study_Room
SRC=/mnt/c/Users/morii/develop/Online_Study_Room/LoC/checkpoints/loc_model_ft.pt
cd $REPO
git pull --ff-only origin master
git log --oneline -1
cd LoC/checkpoints
cp -p loc_model.pt loc_model_pre_ft_20261128.pt
cp $SRC loc_model.pt.tmp && mv loc_model.pt.tmp loc_model.pt
md5sum loc_model.pt loc_model_pre_ft_20261128.pt $SRC
