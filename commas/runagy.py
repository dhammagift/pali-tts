"""Opus (Antigravity CLI `agy`, the owner's subscription) marks the comma runs from the END of the list (rarest first),
so it never meets run4n.py (Kaggle Sonnet, from the start). Out: opus4n.tsv, same format as sonnet4n.tsv.
Stops when the weekly Claude limit left drops below MIN_LEFT %, so the owner keeps the rest.
Usage: python3 runagy.py [batch] [min_left]"""
import json, re, subprocess, sys

BATCH = int(sys.argv[1]) if len(sys.argv) > 1 else 200
MIN_LEFT = int(sys.argv[2]) if len(sys.argv) > 2 else 40
MODEL = 'claude-opus-5-5-medium'
ENC = {'vā', 'ca', 'pi', 'ti', 'kho', 'hi', 'nu', 'pana', 'me', 'te', 'su', 've', 'cā'}
runs = [x['run'].split() for x in json.load(open('runs4n.json'))]
guide = open('guide.md').read()
done = set()
for f in ('sonnet4n.tsv', 'opus4n.tsv', 'gweb4n.tsv'):
    try:
        done |= {int(l.split('\t')[0]) for l in open(f)}
    except FileNotFoundError:
        pass


def clean(i, field):  # same as run4n.py: never after the last word, never before an enclitic
    w = runs[i]
    idx = sorted({int(x) for x in field.replace(' ', '').split(',') if x.isdigit()})
    return [j for j in idx if j < len(w) - 1 and w[j + 1].lower() not in ENC]


def claude_left():
    out = subprocess.run(['agy', 'usage'], capture_output=True, text=True).stdout
    m = re.search(r'Claude and GPT models\s+Weekly Limit Remaining\s+(\d+)%', out)
    return int(m.group(1)) if m else 0


todo = [i for i in reversed(range(len(runs))) if i not in done]
out = open('opus4n.tsv', 'a')
for b in range(0, len(todo), BATCH):
    left = claude_left()
    if left < MIN_LEFT:
        print(f'stop: weekly Claude limit left {left}% < {MIN_LEFT}%', flush=True); break
    ids = todo[b:b + BATCH]
    lines = '\n'.join(f'{i}\t' + ' '.join(f'{x}[{j}]' for j, x in enumerate(runs[i])) for i in ids)
    prompt = f'{guide}\n\n## Input\n{lines}\n\nAnswer with the output lines only, one per input line.'
    ans = subprocess.run(['agy', '-p', prompt, '--model', MODEL, '--disable-slash-commands', '--print-timeout', '1500s'],
                         capture_output=True, text=True, cwd='/tmp').stdout
    got = {}
    for l in ans.splitlines():
        p = l.strip().split('\t')
        if p[0].strip().isdigit() and int(p[0]) in ids:
            got[int(p[0])] = clean(int(p[0]), p[1] if len(p) > 1 else '')
    for i in ids:
        if i in got:
            out.write(f'{i}\t{",".join(map(str, got[i]))}\n')
    out.flush()
    print(f'batch {b // BATCH}: {len(got)}/{len(ids)} answered, Claude week left {left}%', flush=True)
print('end', flush=True)
