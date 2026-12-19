"""LoC の段階ごとのサンプル画像（3×2）を作る。

datasets/{train,test}/<動画>/labels.csv（frame = 動画の秒数）から、次の6枠に1枚ずつ
ランダムにフレームを選び、元動画からその秒の画像を切り出して並べる。

- 不在（LoC = 0 で、attributes.jsonl の最新の判定で person_visible が false のもの）
  LoC = 0 には机に伏せて寝ている場面なども含まれるので、人が写っていないものに絞る
- 5 段階（metrics.CLASS_EDGES の 0-20 / 20-40 / 40-60 / 60-80 / 80-100。LoC > 0 のもの）

なるべく枠ごとに別の動画から選ぶ。使ったシードと、各枠の動画名・秒・LoC を表示する。

    python LoC/tools/make_loc_samples.py [--seed N] [--crop-pos P P P P P P] [--out path.png]

各枠は正方形に切り出す。--crop-pos は枠ごと（不在, 0-20, …, 80-100 の順）の切り出し位置で、
0 = 上端（横長なら左端）、0.5 = 中央、1 = 下端（右端）。手が端に写っているときに寄せる。
いまの loc_stage_samples.png は --seed 115976 --crop-pos 0.5 0.5 1 0.5 1 1
"""

from __future__ import annotations

import argparse
import csv
import json
import random
from pathlib import Path

import cv2
import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt

# dataset.py / metrics.py と同じ値。両者は torch を読み込むので、ここでは import せずに持つ
DATASETS_ROOT = Path(__file__).resolve().parents[1] / "datasets"
LABELS_FILENAME = "labels.csv"
CLASS_EDGES = (0.0, 20.0, 40.0, 60.0, 80.0, 100.0)

VIDEO_EXTENSIONS = (".mp4", ".mov", ".MOV", ".MP4", ".webm")
DEFAULT_OUT = Path(__file__).resolve().parent / "loc_samples" / "loc_stage_samples.png"


def slots() -> list[tuple[str, callable]]:
    """(枠の見出し, (LoC, 人が写っていないか) がその枠に入るか) の6つ。"""
    result = [("不在", lambda v, absent: v == 0.0 and absent)]
    for low, high in zip(CLASS_EDGES[:-1], CLASS_EDGES[1:]):
        last = high == CLASS_EDGES[-1]
        result.append((f"段階 {low:.0f}–{high:.0f}",
                       lambda v, absent, lo=low, hi=high, la=last:
                       v > 0 and lo <= v and (v <= hi if la else v < hi)))
    return result


def absent_frames(directory: Path) -> set[int]:
    """attributes.jsonl の各フレームの最新の判定で person_visible が false のフレーム。"""
    path = directory / "attributes.jsonl"
    latest: dict[int, bool] = {}
    if path.exists():
        with open(path, encoding="utf-8") as fh:
            for line in fh:
                record = json.loads(line)
                visible = record.get("attributes", {}).get("person_visible")
                if visible is not None:
                    latest[int(record["frame"])] = visible is False
    return {frame for frame, absent in latest.items() if absent}


def find_video(directory: Path) -> Path | None:
    for path in sorted(directory.iterdir()):
        if path.suffix in VIDEO_EXTENSIONS:
            return path
    return None


def candidates() -> list[tuple[str, Path, int, float, bool]]:
    """(動画名, 動画ファイル, 秒, LoC, 人が写っていないか) をすべて集める。"""
    rows = []
    for split in ("train", "test"):
        for directory in sorted((DATASETS_ROOT / split).iterdir()):
            labels, video = directory / LABELS_FILENAME, find_video(directory) if directory.is_dir() else None
            if video is None or not labels.exists():
                continue
            absent = absent_frames(directory)
            with open(labels, encoding="utf-8", newline="") as fh:
                for row in csv.DictReader(fh):
                    loc, frame = float(row["LoC"]), int(row["frame"])
                    if loc >= 0:  # -1 は無効
                        rows.append((directory.name, video, frame, loc, frame in absent))
    return rows


def read_frame(video: Path, second: int):
    capture = cv2.VideoCapture(str(video))
    capture.set(cv2.CAP_PROP_ORIENTATION_AUTO, 1)
    capture.set(cv2.CAP_PROP_POS_MSEC, second * 1000.0)
    ok, frame = capture.read()
    capture.release()
    return cv2.cvtColor(frame, cv2.COLOR_BGR2RGB) if ok else None


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--seed", type=int, default=None)
    parser.add_argument("--crop-pos", type=float, nargs=6, default=[0.5] * 6, metavar="P")
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    args = parser.parse_args()
    seed = args.seed if args.seed is not None else random.randrange(10**6)
    rng = random.Random(seed)
    print("seed", seed)

    rows = candidates()
    used_videos: set[str] = set()
    picked = []
    for title, accepts in slots():
        pool = [r for r in rows if accepts(r[3], r[4])]
        fresh = [r for r in pool if r[0] not in used_videos] or pool
        rng.shuffle(fresh)
        for name, video, second, loc, _absent in fresh:  # 読めないフレームは飛ばす
            image = read_frame(video, second)
            if image is not None:
                picked.append((title, name, second, loc, image))
                used_videos.add(name)
                print(f"{title}: {name} {second}s LoC={loc:.2f}")
                break

    plt.rcParams["font.family"] = ["Yu Gothic", "Meiryo", "sans-serif"]
    fig, axes = plt.subplots(2, 3, figsize=(12, 8.9),
                             gridspec_kw={"wspace": 0.03, "hspace": 0.12,
                                          "left": 0.005, "right": 0.995, "top": 0.94, "bottom": 0.005})
    for ax, pos, (title, _name, _second, loc, image) in zip(axes.flat, args.crop_pos, picked):
        # 縦長・横長が混ざるので、正方形に切り出して枠をそろえる（引き伸ばしはしない）
        height, width = image.shape[:2]
        side = min(height, width)
        top, left = round((height - side) * pos), round((width - side) * pos)
        ax.imshow(image[top:top + side, left:left + side])
        ax.set_title(f"{title}（LoC = {loc:.1f}）", fontsize=20, pad=6)
        ax.axis("off")
    args.out.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(args.out, dpi=200, facecolor="white")
    print("wrote", args.out)


if __name__ == "__main__":
    main()
