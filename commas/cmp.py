import sys, json, re
ENC = {'vā','ca','pi','ti','kho','hi','nu','pana','me','te','su','ve','cā'}
pilot = {x['id']: x['run'].split() for x in json.load(open('pilot.json'))}
def load(f):
    d = {}
    for l in open(f):
        p = l.rstrip('\n').split('\t')
        if p[0].strip().isdigit(): d[int(p[0])] = {int(x) for x in (p[1] if len(p) > 1 else '').replace(' ', '').split(',') if x != ''}
    return d
g, h = load('gold.tsv'), load(sys.argv[1])
tp = fp = fn = exact = bad = 0; diffs = []
for i in range(100):
    a, b = g.get(i, set()), h.get(i, set()); w = pilot[i]
    tp += len(a & b); fp += len(b - a); fn += len(a - b); exact += a == b
    bad += sum(1 for k in b if k + 1 < len(w) and w[k + 1].lower() in ENC) + sum(1 for k in b if k >= len(w) - 1)
    if a != b and i < 7 or len(a ^ b) >= 3: diffs.append(f'{i}: gold {sorted(a)} got {sorted(b)} | {" ".join(w)[:110]}')
p = tp / max(1, tp + fp); r = tp / max(1, tp + fn)
print(f'{sys.argv[1]}: precision {p:.2f} recall {r:.2f} F1 {2*p*r/max(1e-9,p+r):.2f}; lines exact {exact}/100; before-enclitic/last-word {bad}; commas {tp+fp} vs gold {tp+fn}')
print('\n'.join(diffs[:14]))
