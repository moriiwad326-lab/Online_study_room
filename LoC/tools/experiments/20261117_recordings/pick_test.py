"""新規録画(rec_*)から test に回す動画の組み合わせを探す。
条件: 行数がおよそ新規全体の20%、平均・SD・20点刻み分布が新規全体に近い、日付が分散。
usage: python pick_test.py <datasets/train>
"""
import csv, itertools, math, sys
from pathlib import Path

root = Path(sys.argv[1])
BINS = [(0, 20), (20, 40), (40, 60), (60, 80), (80, 101)]
agg = {}
for d in sorted(root.glob('rec_*')):
    with open(d / 'labels.csv', encoding='utf-8') as f:
        v = [float(r['LoC']) for r in csv.DictReader(f) if float(r['LoC']) >= 0]
    agg[d.name] = (len(v), sum(v), sum(x * x for x in v), [sum(lo <= x < hi for x in v) for lo, hi in BINS])


def combine(names):
    n = sum(agg[x][0] for x in names); s = sum(agg[x][1] for x in names); q = sum(agg[x][2] for x in names)
    b = [sum(agg[x][3][i] for x in names) for i in range(5)]
    m = s / n
    return n, m, math.sqrt(max(q / n - m * m, 0)), [c / n for c in b]


names = list(agg)
N, M, S, B = combine(names)
print(f'new total rows={N} mean={M:.1f} sd={S:.1f} bins={[round(b*100,1) for b in B]}')
for x in names:
    n, m, s, b = combine([x]); print(f'  {x} rows={n} mean={m:.1f} sd={s:.1f}')

best = []
for k in (4, 5, 6):
    for combo in itertools.combinations(names, k):
        n = sum(agg[x][0] for x in combo)
        frac = n / N
        if not 0.17 <= frac <= 0.23:
            continue
        if len({x.split('_')[1] for x in combo}) < k - 1:
            continue  # 同じ日の録画に偏らない
        _, m, s, b = combine(combo)
        score = abs(m - M) / S + abs(s - S) / S + sum(abs(x - y) for x, y in zip(b, B)) + abs(frac - 0.2) * 2
        best.append((score, combo, n, m, s, b))
best.sort()
for score, combo, n, m, s, b in best[:10]:
    print(f'{score:.3f} rows={n} ({n/N*100:.1f}%) mean={m:.1f} sd={s:.1f} bins={[round(x*100,1) for x in b]} {combo}')
