"""datasets/{train,test} の全動画の labels.csv を attributes.jsonl から作り直す（qwen は呼ばない）。

フレーム画像を消した動画もあるので、フレーム番号は features.npz から取る（build_features は
全フレームを順に処理しているので、抽出したフレームの一覧と一致する）。
元の labels.csv は labels_pre_slump_20261118.csv として残し、変化を集計する。
"""
import csv
import sys
from pathlib import Path

LOC = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(LOC / "tools"))

import numpy as np

from convert_LoC_from_frame import compose_labels_from_attributes

BACKUP = "labels_pre_slump_20261118.csv"


def read(path):
    with open(path, encoding="utf-8") as f:
        return {int(r["frame"]): float(r["LoC"]) for r in csv.DictReader(f)}


total = changed = decreased = 0
delta_sum = 0.0
for subset in ("train", "test"):
    for d in sorted(p for p in (LOC / "datasets" / subset).iterdir() if p.is_dir()):
        labels, backup = d / "labels.csv", d / BACKUP
        if not (d / "attributes.jsonl").exists():
            continue
        if not backup.exists():
            backup.write_bytes(labels.read_bytes())
        frames = np.load(d / "features.npz")["frames"]
        compose_labels_from_attributes(str(d), [f"{int(n)}.jpg" for n in frames])
        before, after = read(backup), read(labels)
        if before.keys() != after.keys():
            print(f"!! 行の集合が変わった: {d.name}")
        diffs = [after[k] - before[k] for k in before if k in after]
        n_changed = sum(1 for x in diffs if abs(x) > 1e-6)
        n_dec = sum(1 for x in diffs if x < -1e-6)
        total += len(diffs); changed += n_changed; decreased += n_dec; delta_sum += sum(diffs)
        print(f"{subset}/{d.name:<30} rows={len(diffs):5d} changed={n_changed:5d} "
              f"mean {np.mean(list(before.values())):5.1f} -> {np.mean(list(after.values())):5.1f}"
              + (f"  下がった行={n_dec}" if n_dec else ""))
print(f"\n合計 rows={total} changed={changed} ({changed / total * 100:.1f}%) 下がった行={decreased} "
      f"平均変化=+{delta_sum / total:.2f}")
