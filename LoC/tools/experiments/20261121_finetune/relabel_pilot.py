"""同じフレームを、今のプロンプトで「回転を反映しない向き」と「正立」の両方で qwen に判定させて比べる。

Windows の .venv（ollama あり）で実行する。結果は <out_root>/pilot.jsonl に追記する（再開可）。
"""
import json
import os
import sys
from pathlib import Path

import numpy as np

LOC = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(LOC / "tools"))
import qwen3_5 as qwen
from loc_rubric import compose_loc

out_root = Path(sys.argv[1])
per_video = int(sys.argv[2]) if len(sys.argv) > 2 else 30
result_path = out_root / "pilot.jsonl"
done = set()
if result_path.exists():
    for line in open(result_path, encoding="utf-8"):
        r = json.loads(line); done.add((r["video"], r["orientation"], r["frame"]))

for name in ("IMG_7636", "IMG_7631"):
    files = {o: sorted((out_root / name / o).glob("*.jpg"), key=lambda p: int(p.stem)) for o in ("raw", "upright")}
    count = len(files["raw"])
    targets = np.linspace(12, count - 1, per_video).round().astype(int)
    for index in targets:
        for orientation in ("raw", "upright"):
            paths = [str(p) for p in files[orientation]]
            frame = int(Path(paths[index]).stem)
            if (name, orientation, frame) in done:
                continue
            context = qwen.build_context_paths(paths, int(index), qwen.DEFAULT_CONTEXT_OFFSETS)
            attrs = qwen.evaluate_attributes(context, offsets=qwen.DEFAULT_CONTEXT_OFFSETS, interval=5)
            for key in ("note", "samples"):
                attrs.pop(key, None)
            level = attrs.pop("level", None)
            reason = attrs.pop("level_reason", "")
            loc = compose_loc(attrs, level)
            record = {"video": name, "orientation": orientation, "frame": frame, "level": level,
                      "loc": loc, "reason": reason, "attributes": attrs}
            with open(result_path, "a", encoding="utf-8") as fh:
                fh.write(json.dumps(record, ensure_ascii=False) + "\n")
            print(name, orientation, frame, level, None if loc is None else round(loc, 1), flush=True)
