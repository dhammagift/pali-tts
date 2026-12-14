"""F1 of one comma file against another (the first is the reference). Usage: python3 pair.py ref.tsv other.tsv [ids-file]"""
import sys
def load(f):
    d = {}
    for l in open(f):
        p = l.rstrip('\n').split('\t')
        if p[0].isdigit(): d[int(p[0])] = {int(x) for x in (p[1] if len(p) > 1 else '').split(',') if x.isdigit()}
    return d
a, b = load(sys.argv[1]), load(sys.argv[2])
ids = [int(x) for x in open(sys.argv[3]).read().split()] if len(sys.argv) > 3 else sorted(a.keys() & b.keys())
ids = [i for i in ids if i in a and i in b]
tp = sum(len(a[i] & b[i]) for i in ids); fp = sum(len(b[i] - a[i]) for i in ids); fn = sum(len(a[i] - b[i]) for i in ids)
p, r = tp / max(1, tp + fp), tp / max(1, tp + fn)
print(f'{len(ids)} runs: precision {p:.2f} recall {r:.2f} F1 {2*p*r/max(1e-9,p+r):.2f}')
