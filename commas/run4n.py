"""Sonnet (Kaggle AI credit, local bridge) marks comma pauses by meaning in every comma-less 6+ word run of DN, MN, SN, AN.
In: runs4n.json (runs4n.py), guide.md. Out: sonnet4n.tsv, one line per run: index in runs4n.json <TAB> word indices.
Resumable: runs already in sonnet4n.tsv are skipped. Stops on 403 (the day's credit is spent).
Usage: python3 run4n.py [max_batches] [threads]"""
import json, sys, urllib.error
sys.path.insert(0, '/root/claude-tools')
from gemini_ask import URL, key
import urllib.request

MODEL, BATCH = 'anthropic/claude-sonnet-5@default', 120
ENC = {'vā', 'ca', 'pi', 'ti', 'kho', 'hi', 'nu', 'pana', 'me', 'te', 'su', 've', 'cā'}
runs = [x['run'].split() for x in json.load(open('runs4n.json'))]
guide = open('guide.md').read()
done = set()
for f in ('sonnet4n.tsv', 'opus4n.tsv', 'gweb4n.tsv'):  # opus4n.tsv: runagy.py, Opus on the owner's subscription
    try:
        done |= {int(l.split('\t')[0]) for l in open(f)}
    except FileNotFoundError:
        pass
todo = [i for i in range(len(runs)) if i not in done]
k = key()


def ask(prompt):
    body = json.dumps({'model': MODEL, 'messages': [{'role': 'user', 'content': prompt}]}).encode()
    req = urllib.request.Request(URL, body, {'Content-Type': 'application/json', 'Authorization': f'Bearer {k}'})
    return json.load(urllib.request.urlopen(req, timeout=900))['choices'][0]['message']['content']


def clean(i, field):
    w = runs[i]
    idx = sorted({int(x) for x in field.replace(' ', '').split(',') if x.isdigit()})
    # never after the last word, never before an enclitic
    return [j for j in idx if j < len(w) - 1 and w[j + 1].lower() not in ENC]


maxb = int(sys.argv[1]) if len(sys.argv) > 1 else 10**9
THREADS = int(sys.argv[2]) if len(sys.argv) > 2 else 4
import threading, concurrent.futures
lock, stop = threading.Lock(), threading.Event()
out = open('sonnet4n.tsv', 'a')
batches = [todo[b:b + BATCH] for b in range(0, len(todo), BATCH)][:maxb]


def work(n, ids):
    if stop.is_set():
        return
    lines = '\n'.join(f'{i}\t' + ' '.join(f'{x}[{j}]' for j, x in enumerate(runs[i])) for i in ids)
    prompt = f'{guide}\n\n## Input\n{lines}\n\nAnswer with the output lines only, one per input line.'
    for attempt in range(3):
        try:
            ans = ask(prompt)
            break
        except urllib.error.HTTPError as e:
            if e.code == 403:
                stop.set(); print(f'403 at batch {n}: Kaggle credit spent for today', flush=True); return
            print(f'batch {n}: HTTP {e.code}, retry', flush=True)
        except Exception as e:
            print(f'batch {n}: {type(e).__name__}, retry', flush=True)
    else:
        print(f'batch {n}: failed 3 times, left for the next run', flush=True); return
    got = {}
    for l in ans.splitlines():
        p = l.strip().split('\t')
        if p and p[0].strip().isdigit() and int(p[0]) in ids:
            got[int(p[0])] = clean(int(p[0]), p[1] if len(p) > 1 else '')
    with lock:
        for i in ids:
            if i in got:
                out.write(f'{i}\t{",".join(map(str, got[i]))}\n')
        out.flush()
    print(f'batch {n}: {len(got)}/{len(ids)} answered', flush=True)


with concurrent.futures.ThreadPoolExecutor(THREADS) as ex:
    list(ex.map(work, range(len(batches)), batches))
print('done' if not stop.is_set() else 'stopped on 403', flush=True)
