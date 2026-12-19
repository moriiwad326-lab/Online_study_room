"""seq_len=1 と 12 で test / train の窓（教師ラベルの位置と値）が一致するかを確かめる。"""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from training.dataset import DEFAULT_TEST_DIR, DEFAULT_TRAIN_DIR, LoCSequenceDataset

for root in (DEFAULT_TRAIN_DIR, DEFAULT_TEST_DIR):
    a = LoCSequenceDataset(root, seq_len=12, label_smooth=5)
    b = LoCSequenceDataset(root, seq_len=1, label_smooth=5)
    sa = {(v, p): l for v, p, l in a.samples}
    sb = {(v, p): l for v, p, l in b.samples}
    extra = set(sb) - set(sa)
    diff = sum(1 for k in sa if k in sb and abs(sa[k] - sb[k]) > 1e-9)
    print(f"{root.name}: seq12={len(sa)} seq1={len(sb)} seq1だけの窓={len(extra)} ラベル値が違う窓={diff}")
