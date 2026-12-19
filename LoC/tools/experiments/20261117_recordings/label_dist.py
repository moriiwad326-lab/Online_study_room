"""LoC ラベル分布の集計。usage: python label_dist.py <datasets_root> [--json out.json]"""
import csv, json, sys, statistics
from collections import Counter
from pathlib import Path

root = Path(sys.argv[1])
out_json = sys.argv[sys.argv.index('--json') + 1] if '--json' in sys.argv else None
BINS = [(0, 20), (20, 40), (40, 60), (60, 80), (80, 101)]
LEVELS = [10, 30, 50, 70, 90]


def load(d):
    locs = []
    with open(d / 'labels.csv', encoding='utf-8') as f:
        for r in csv.DictReader(f):
            v = float(r['LoC'])
            if v >= 0:
                locs.append(v)
    recs = {}
    with open(d / 'attributes.jsonl', encoding='utf-8') as f:
        for line in f:
            try:
                r = json.loads(line)
            except Exception:
                continue
            if r.get('schema_version') == 5:
                recs[r['frame']] = r
    return locs, list(recs.values())


def summarize(locs, recs):
    n = len(locs)
    lv = Counter(r.get('level') for r in recs)
    a = [r.get('attributes', {}) for r in recs]
    m = len(a) or 1
    def rate(pred):
        return sum(1 for x in a if pred(x)) / m
    return {
        'rows': n,
        'evals': len(recs),
        'mean': statistics.mean(locs) if locs else float('nan'),
        'sd': statistics.pstdev(locs) if len(locs) > 1 else float('nan'),
        'median': statistics.median(locs) if locs else float('nan'),
        'bins': [sum(1 for v in locs if lo <= v < hi) / max(n, 1) for lo, hi in BINS],
        'zero': sum(1 for v in locs if v == 0) / max(n, 1),
        'levels': {k: lv.get(k, 0) / m for k in LEVELS},
        'level_none': lv.get(None, 0) / m,
        'absent': rate(lambda x: x.get('person_visible') is False),
        'phone_in_hand': rate(lambda x: x.get('phone') == 'in_hand'),
        'pen_tip': rate(lambda x: x.get('pen_tip_on_paper') is True),
        'device': rate(lambda x: x.get('device_in_use') in ('pc', 'tablet')),
        'head_down': rate(lambda x: x.get('head_posture') == 'down'),
        'writing_inc': rate(lambda x: x.get('writing_increased') is True),
    }


def fmt_row(name, s):
    b = ' '.join(f'{v*100:5.1f}' for v in s['bins'])
    l = ' '.join(f'{s["levels"][k]*100:5.1f}' for k in LEVELS)
    return (f'{name[:28]:<28} {s["rows"]:6d} {s["evals"]:5d} {s["mean"]:5.1f} {s["sd"]:5.1f} | {b} | {l} |'
            f' {s["absent"]*100:5.1f} {s["phone_in_hand"]*100:5.1f} {s["pen_tip"]*100:5.1f} {s["device"]*100:5.1f} {s["head_down"]*100:5.1f}')


HEADER = (f'{"video":<28} {"rows":>6} {"eval":>5} {"mean":>5} {"sd":>5} |'
          f' {"0-20":>5} {"20-40":>5} {"40-60":>5} {"60-80":>5} {"80+":>5} |'
          f' {"L10":>5} {"L30":>5} {"L50":>5} {"L70":>5} {"L90":>5} |'
          f' {"不在":>4} {"スマホ":>3} {"ペン先":>3} {"端末":>4} {"突伏":>4}')

result = {}
for subset in ('train', 'test'):
    groups = {'new(rec_*)': ([], []), 'old': ([], [])}
    print(f'\n===== {subset} =====  (bins/levels/attrs are %)')
    print(HEADER)
    for d in sorted(p for p in (root / subset).iterdir() if p.is_dir()):
        if not (d / 'labels.csv').exists():
            continue
        locs, recs = load(d)
        s = summarize(locs, recs)
        result[f'{subset}/{d.name}'] = s
        g = groups['new(rec_*)' if d.name.startswith('rec_') else 'old']
        g[0].extend(locs); g[1].extend(recs)
        print(fmt_row(d.name, s))
    print('-' * len(HEADER))
    all_l, all_r = [], []
    for k, (l, r) in groups.items():
        if l:
            s = summarize(l, r); result[f'{subset}/__{k}'] = s
            print(fmt_row(f'[{k}]', s))
        all_l += l; all_r += r
    s = summarize(all_l, all_r); result[f'{subset}/__all'] = s
    print(fmt_row('[ALL]', s))

if out_json:
    Path(out_json).write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding='utf-8')
