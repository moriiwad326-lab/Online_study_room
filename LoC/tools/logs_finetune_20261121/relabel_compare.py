"""パイロットの判定（横倒し/正立）と、今の labels.csv・attributes.jsonl を並べる。"""
import csv
import json
import sys
from collections import Counter
from pathlib import Path

import numpy as np

sys.stdout.reconfigure(encoding="utf-8")
LOC = Path(__file__).resolve().parents[2]
pilot = [json.loads(l) for l in open(Path(sys.argv[1]) / "pilot.jsonl", encoding="utf-8")]
splits = {"IMG_7636": "test", "IMG_7631": "train"}
for name, split in splits.items():
    d = LOC / "datasets" / split / name
    labels = {int(r["frame"]): float(r["LoC"]) for r in csv.DictReader(open(d / "labels.csv", encoding="utf-8"))}
    rec = {}
    for r in pilot:
        if r["video"] == name and r["loc"] is not None:
            rec.setdefault(r["frame"], {})[r["orientation"]] = r
    frames = sorted(f for f in rec if len(rec[f]) == 2)
    raw = np.array([rec[f]["raw"]["loc"] for f in frames]); up = np.array([rec[f]["upright"]["loc"] for f in frames])
    cur = np.array([labels.get(f, np.nan) for f in frames])
    print(f"== {name}（{split}）{len(frames)} フレーム")
    print(f"  LoC 平均: 今のラベル={np.nanmean(cur):.1f}  横倒しで付け直し={raw.mean():.1f}  正立で付け直し={up.mean():.1f}")
    print(f"  |横倒し-正立| 平均={np.abs(raw-up).mean():.1f}  |今のラベル-横倒し|={np.nanmean(np.abs(cur-raw)):.1f}  |今のラベル-正立|={np.nanmean(np.abs(cur-up)):.1f}")
    for key in ("person_visible", "head_posture", "pen_tip_on_paper", "pen_held", "phone", "device_in_use", "hands_in_frame"):
        c_raw = Counter(str(rec[f]["raw"]["attributes"].get(key)) for f in frames)
        c_up = Counter(str(rec[f]["upright"]["attributes"].get(key)) for f in frames)
        print(f"  {key:17} 横倒し={dict(c_raw.most_common(4))}  正立={dict(c_up.most_common(4))}")
    lv_raw = Counter(rec[f]["raw"]["level"] for f in frames); lv_up = Counter(rec[f]["upright"]["level"] for f in frames)
    print(f"  段階 横倒し={dict(sorted(lv_raw.items(), key=lambda x: str(x[0])))}  正立={dict(sorted(lv_up.items(), key=lambda x: str(x[0])))}")
    worst = sorted(frames, key=lambda f: -abs(rec[f]["raw"]["loc"] - rec[f]["upright"]["loc"]))[:3]
    for f in worst:
        print(f"   frame {f}: 横倒し {rec[f]['raw']['loc']:.0f}「{rec[f]['raw']['reason']}」 / 正立 {rec[f]['upright']['loc']:.0f}「{rec[f]['upright']['reason']}」")
