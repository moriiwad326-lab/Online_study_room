"""ConvNeXt をファインチューニングするための画像キャッシュを作る。

`features.npz` の `frames`（= 抽出時の秒数）と同じ並びで、推論と同じリサイズ・中央切り出しまで
行った画素を `(N, 3, 224, 224)` の uint8 で保存する（正規化は学習時に GPU で行う）。1フレーム
150KB なので全動画でも数GB に収まり、学習中に 4K 動画を毎回デコードし直さずに済む。

フレームの取り出し元:
- 動画ディレクトリに `<秒>.jpg` が残っていればそれを読む（サーバー録画の rec_* など）
- 無ければ同じディレクトリの元動画（.MOV / .mp4）を `convert_frame_from_video.py` と同じ
  方法（CAP_PROP_POS_MSEC で秒シーク）で読み、元の抽出と同じく JPEG に1度通してから使う

動画の向き: スマホの動画は回転メタデータ（90/180/270°）を持つ。`convert_frame_from_video.py` と
同じく回転を反映した正立の向きで切り出す（2026-11-21 に、横倒しのまま作られていた features.npz を
正立で作り直した）。古い features.npz と突き合わせるときだけ `--no-auto-rotate` を使う。

`--verify` を付けると、キャッシュから凍結 ConvNeXt で特徴を出し直して `features.npz` の
`image` とのコサイン類似度を表示する。元動画から切り出し直した動画は、元の抽出と同じフレームが
取れていれば 0.99 以上になる。

出力: `<cache-dir>/<train|test>/<動画名>/pixels.npy` と `frames.npy`

使い方（WSL の CUDA 環境で、キャッシュは WSL 側のディスクに置くと読み込みが速い）:
    python LoC/tools/build_frame_cache.py --cache-dir ~/loc_cache --workers 8 --verify
"""

from __future__ import annotations

import argparse
import sys
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path
from typing import List, Optional, Tuple

import cv2
import numpy as np

SCRIPT_DIR = Path(__file__).resolve().parent
PACKAGE_ROOT = SCRIPT_DIR.parent
for path in (str(SCRIPT_DIR), str(PACKAGE_ROOT)):
    if path not in sys.path:
        sys.path.insert(0, path)

from convert_frame_from_video import VIDEO_EXTS

DATASETS_ROOT = PACKAGE_ROOT / "datasets"
DEFAULT_INPUTS = (DATASETS_ROOT / "train", DATASETS_ROOT / "test")
DEFAULT_CACHE_DIR = PACKAGE_ROOT / "cache" / "frames"
FEATURES_FILENAME = "features.npz"
PIXELS_FILENAME = "pixels.npy"
FRAMES_FILENAME = "frames.npy"
# cv2.imwrite の既定品質。元の抽出（convert_frame_from_video.py）と同じ劣化を再現する
JPEG_QUALITY = 95


def cache_dir_for(cache_root: Path, video_dir: Path) -> Path:
    """動画ディレクトリ（datasets/<split>/<動画名>）に対応するキャッシュの置き場所。"""
    return Path(cache_root) / video_dir.parent.name / video_dir.name


def find_video_file(video_dir: Path) -> Optional[Path]:
    for candidate in sorted(video_dir.iterdir()):
        if candidate.is_file() and candidate.suffix.lower() in VIDEO_EXTS:
            return candidate
    return None


class FrameSource:
    """フレーム番号（秒）から BGR 画像を返す。jpg があれば jpg、無ければ元動画を読む。"""

    def __init__(self, video_dir: Path, auto_rotate: bool = True):
        self.video_dir = video_dir
        self.auto_rotate = auto_rotate
        self.capture = None
        self.fps = 0.0
        self.video_path = find_video_file(video_dir)

    def read(self, second: int) -> Optional[np.ndarray]:
        jpg = self.video_dir / f"{second}.jpg"
        if jpg.exists():
            return cv2.imread(str(jpg))
        if self.video_path is None:
            return None
        if self.capture is None:
            self.capture = cv2.VideoCapture(str(self.video_path))
            self.capture.set(cv2.CAP_PROP_ORIENTATION_AUTO, 1 if self.auto_rotate else 0)
            if not self.capture.isOpened():
                raise RuntimeError(f"動画を開けません: {self.video_path}")
            self.fps = self.capture.get(cv2.CAP_PROP_FPS) or 0.0
        # convert_frame_from_video.extract_every_n_seconds と同じシーク方法
        self.capture.set(cv2.CAP_PROP_POS_MSEC, float(second) * 1000.0)
        ok, frame = self.capture.read()
        if not ok and self.fps > 0:
            self.capture.set(cv2.CAP_PROP_POS_FRAMES, int(second * self.fps))
            ok, frame = self.capture.read()
        if not ok:
            return None
        encoded_ok, encoded = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, JPEG_QUALITY])
        return cv2.imdecode(encoded, cv2.IMREAD_COLOR) if encoded_ok else frame

    @property
    def kind(self) -> str:
        if self.capture is None:
            return "jpg"
        return "video" if self.auto_rotate else "video・回転を反映せず"

    def close(self):
        if self.capture is not None:
            self.capture.release()


def build_one(video_dir: Path, cache_root: Path, overwrite: bool = False,
              batch_size: int = 32, auto_rotate: bool = True) -> Tuple[str, str]:
    """1動画ぶんのキャッシュを作る。(動画名, 結果の説明) を返す。"""
    import torch

    from models.ConvNeXT.image_feature_extractor import load_processor, preprocess_uint8

    # 動画ごとにプロセスを分けて並列化するので、1プロセス内のスレッドは絞る
    torch.set_num_threads(2)
    cv2.setNumThreads(2)

    out_dir = cache_dir_for(cache_root, video_dir)
    pixels_path = out_dir / PIXELS_FILENAME
    frames_path = out_dir / FRAMES_FILENAME
    frames = np.load(video_dir / FEATURES_FILENAME)["frames"]
    if pixels_path.exists() and frames_path.exists() and not overwrite:
        if np.array_equal(np.load(frames_path), frames):
            return video_dir.name, "既存のためスキップ"

    processor = load_processor()
    source = FrameSource(video_dir, auto_rotate=auto_rotate)
    out_dir.mkdir(parents=True, exist_ok=True)
    tmp_path = out_dir / (PIXELS_FILENAME + ".tmp")
    pixels = np.lib.format.open_memmap(tmp_path, mode="w+", dtype=np.uint8,
                                       shape=(len(frames), 3, 224, 224))
    missing: List[int] = []
    previous: Optional[np.ndarray] = None
    batch: List[np.ndarray] = []
    start = 0
    try:
        for second in frames:
            image = source.read(int(second))
            if image is None:
                # 読めないフレームは直前のフレームで埋める（並びを features.npz と揃えるため）
                missing.append(int(second))
                image = previous if previous is not None else np.zeros((720, 1280, 3), np.uint8)
            previous = image
            batch.append(image)
            if len(batch) >= batch_size:
                pixels[start:start + len(batch)] = preprocess_uint8(processor, batch).numpy()
                start += len(batch)
                batch = []
        if batch:
            pixels[start:start + len(batch)] = preprocess_uint8(processor, batch).numpy()
        pixels.flush()
        del pixels
        tmp_path.replace(pixels_path)
        np.save(frames_path, frames)
    finally:
        source.close()
    note = f"{len(frames)} フレーム（{source.kind}）"
    if missing:
        note += f" / 読めず直前で埋めた: {len(missing)}（{missing[:5]}…）"
    return video_dir.name, note


def verify(video_dirs: List[Path], cache_root: Path, device: Optional[str] = None) -> None:
    """キャッシュから凍結 ConvNeXt で特徴を出し、features.npz の image と比べる。"""
    import torch

    from models.ConvNeXT.image_feature_extractor import ConvNextBackbone, ImageFeatureExtractor, normalize_pixels

    extractor = ImageFeatureExtractor(device=device)
    backbone = ConvNextBackbone(extractor.model, train_stages=0).to(extractor.device).eval()
    print("\n検証: キャッシュ → 凍結 ConvNeXt の特徴と features.npz の image のコサイン類似度")
    for video_dir in video_dirs:
        pixels = np.load(cache_dir_for(cache_root, video_dir) / PIXELS_FILENAME, mmap_mode="r")
        cached = np.load(video_dir / FEATURES_FILENAME)["image"]
        outputs = []
        with torch.no_grad():
            for start in range(0, len(pixels), 128):
                chunk = torch.from_numpy(np.array(pixels[start:start + 128]))
                outputs.append(backbone(normalize_pixels(chunk.to(extractor.device))).cpu().numpy())
        features = np.concatenate(outputs)
        cos = (features * cached).sum(1) / (
            np.linalg.norm(features, axis=1) * np.linalg.norm(cached, axis=1) + 1e-8)
        flag = "" if np.percentile(cos, 5) >= 0.95 else "  ← 要確認"
        print(f"  {video_dir.parent.name}/{video_dir.name}: 平均={cos.mean():.4f} "
              f"5%点={np.percentile(cos, 5):.4f} 最小={cos.min():.4f}{flag}")


def list_video_dirs(inputs: List[str]) -> List[Path]:
    video_dirs: List[Path] = []
    for raw in inputs:
        root = Path(raw).expanduser().resolve()
        if not root.exists():
            print(f"存在しないためスキップ: {root}")
            continue
        candidates = [root] if (root / FEATURES_FILENAME).exists() else sorted(root.iterdir())
        video_dirs += [d for d in candidates if d.is_dir() and (d / FEATURES_FILENAME).exists()]
    return video_dirs


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="ConvNeXt ファインチューニング用の 224px 画像キャッシュを作る")
    parser.add_argument("inputs", nargs="*", default=[str(p) for p in DEFAULT_INPUTS],
                        help="動画ディレクトリ、またはそれらを含む datasets/train・datasets/test")
    parser.add_argument("--cache-dir", default=str(DEFAULT_CACHE_DIR))
    parser.add_argument("--workers", type=int, default=4, help="並列に処理する動画の数")
    parser.add_argument("--overwrite", action="store_true")
    parser.add_argument("--no-auto-rotate", action="store_true",
                        help="動画の回転メタデータを反映せずに切り出す（横倒しで作られた古い特徴と突き合わせる用）")
    parser.add_argument("--verify", action="store_true", help="作成後に features.npz と突き合わせる")
    parser.add_argument("--device", default=None)
    args = parser.parse_args(argv)

    cache_root = Path(args.cache_dir).expanduser().resolve()
    video_dirs = list_video_dirs(args.inputs)
    print(f"{len(video_dirs)} 本 → {cache_root}", flush=True)
    # 長い動画から先に投げると並列の待ちが減る
    order = sorted(video_dirs, key=lambda d: -len(np.load(d / FEATURES_FILENAME)["frames"]))
    with ProcessPoolExecutor(max_workers=max(1, args.workers)) as pool:
        futures = {pool.submit(build_one, d, cache_root, args.overwrite,
                               auto_rotate=not args.no_auto_rotate): d for d in order}
        for future in as_completed(futures):
            name, note = future.result()
            print(f"  {futures[future].parent.name}/{name}: {note}", flush=True)

    if args.verify:
        verify(video_dirs, cache_root, device=args.device)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
