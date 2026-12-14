"""Take a browser-Gemini answer for one portion (gweb/answer-NN.txt) into gweb4n.tsv, same format as sonnet4n.tsv.
Checks the ids against gweb/part-NN.txt and applies run4n's clean() (never after the last word or before an enclitic).
Usage: python3 gweb_take.py NN   (NNb, NNc...: a redo in gweb/answer-NNb.txt, its rows replace the old ones)"""
import json, re, sys
ENC = {'vā', 'ca', 'pi', 'ti', 'kho', 'hi', 'nu', 'pana', 'me', 'te', 'su', 've', 'cā'}
runs = [x['run'].split() for x in json.load(open('runs4n.json'))]
arg = sys.argv[1]; suf = arg.lstrip('0123456789'); redo = bool(suf); n = arg[:len(arg) - len(suf)].zfill(2)
want = [int(m) for m in re.findall(r'^(\d+)\t', open(f'gweb/part-{n}.txt').read().split('## Input', 1)[1], re.M)]
have = {int(l.split('\t')[0]) for l in open('gweb4n.tsv')} if __import__('os').path.exists('gweb4n.tsv') else set()
got, bad = {}, 0
for l in open(f'gweb/answer-{n}{suf}.txt'):
    p = l.split()
    if p and p[0].isdigit() and int(p[0]) in want:
        i, w = int(p[0]), runs[int(p[0])]
        idx = sorted({int(x) for x in (p[1] if len(p) > 1 else '').replace(' ', '').split(',') if x.isdigit()})
        bad += sum(j >= len(w) - 1 for j in idx)  # past the last word: a sign of a made-up answer
        got[i] = [j for j in idx if j < len(w) - 1 and w[j + 1].lower() not in ENC]
if redo and got:  # drop the old rows of the redone ids
    keep = [l for l in open('gweb4n.tsv') if int(l.split('\t')[0]) not in got]
    open('gweb4n.tsv', 'w').writelines(keep); have -= set(got)
with open('gweb4n.tsv', 'a') as o:
    for i in want:
        if i in got and i not in have:
            o.write(f'{i}\t{",".join(map(str, got[i]))}\n')
print(f'part {n}: {len(got)}/{len(want)} answered, missing {[i for i in want if i not in got][:10]}, indices past the run end: {bad}')
