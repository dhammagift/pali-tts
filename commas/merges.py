"""CTC (no language model) on takes of a line: which Pali word boundaries were not heard.
stdin: JSON [{"id", "text", "files": [...]}]; stdout: JSON {id: {boundary index k (after word k): takes missed}}."""
import sys, subprocess, json, re, numpy as np, torch
sys.path.insert(0, '/var/www/pali-tts')
from pali_ipa import to_script
from transformers import Wav2Vec2Processor, Wav2Vec2ForCTC
torch.set_num_threads(3)
NAME = 'theainerd/Wav2Vec2-large-xlsr-hindi'
proc = Wav2Vec2Processor.from_pretrained(NAME); model = Wav2Vec2ForCTC.from_pretrained(NAME).eval()
norm = lambda s: re.sub(r'[^ऀ-ॿ]', '', s).replace('़', '').replace('ँ', 'ं')
def hear(f):
    pcm = subprocess.run(['ffmpeg', '-loglevel', 'error', '-i', f, '-f', 'f32le', '-ar', '16000', '-ac', '1', '-'], capture_output=True, check=True).stdout
    x = proc(np.frombuffer(pcm, np.float32), sampling_rate=16000, return_tensors='pt').input_values
    with torch.no_grad():
        return proc.batch_decode(model(x).logits.argmax(-1))[0]
def missed(words, hyp):
    e = [norm(to_script(w, 'deva')) for w in words]
    keep = [k for k, w in enumerate(e) if w]
    E = ''.join(e); h = [norm(w) for w in hyp.split()]; h = [w for w in h if w]; H = ''.join(h)
    hb = list(np.cumsum([len(w) for w in h])[:-1])
    n, m = len(E), len(H); d = np.zeros((n + 1, m + 1), int); d[:, 0] = range(n + 1); d[0, :] = range(m + 1)
    for i in range(1, n + 1):
        for j in range(1, m + 1):
            d[i, j] = min(d[i-1, j] + 1, d[i, j-1] + 1, d[i-1, j-1] + (E[i-1] != H[j-1]))
    pos = {}; i, j = n, m
    while i > 0 or j > 0:
        pos.setdefault(j, i)
        if i and j and d[i, j] == d[i-1, j-1] + (E[i-1] != H[j-1]): i, j = i - 1, j - 1
        elif i and d[i, j] == d[i-1, j] + 1: i -= 1
        else: j -= 1
    hm = [pos.get(b, 0) for b in hb]
    cum = np.cumsum([len(w) for w in e])
    return [k for k in keep[:-1] if not any(abs(cum[k] - x) <= 1 for x in hm)]
out = {}
for item in json.load(sys.stdin):
    words = item['text'].split(); cnt = {}
    for f in item['files']:
        for k in missed(words, hear(f)): cnt[k] = cnt.get(k, 0) + 1
    out[item['id']] = cnt
print(json.dumps(out))
