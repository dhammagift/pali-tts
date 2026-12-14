"""Word boundaries heard: Whisper (language hi, Devanagari, puts its own spaces) on each clip; its text aligned
to the expected Pali in Devanagari by characters with the spaces taken out; an expected word boundary counts as
heard when Whisper put a space within 1 char of it. recall = heard / expected boundaries; extra = Whisper's
spaces inside our words (a word heard split). Usage: wb.py model clip.mp3:pali text ..."""
import sys, subprocess, json, re, numpy as np, torch
sys.path.insert(0, '/var/www/pali-tts')
from pali_ipa import to_script
from transformers import WhisperProcessor, WhisperForConditionalGeneration, Wav2Vec2Processor, Wav2Vec2ForCTC
torch.set_num_threads(3)
name = sys.argv[1]
CTC = 'whisper' not in name
if CTC: proc = Wav2Vec2Processor.from_pretrained(name); model = Wav2Vec2ForCTC.from_pretrained(name).eval()
else: proc = WhisperProcessor.from_pretrained(name); model = WhisperForConditionalGeneration.from_pretrained(name).eval()
def hear(f):
    pcm = subprocess.run(['ffmpeg', '-loglevel', 'error', '-i', f, '-f', 'f32le', '-ar', '16000', '-ac', '1', '-'], capture_output=True, check=True).stdout
    a = np.frombuffer(pcm, np.float32)
    if CTC:
        x = proc(a, sampling_rate=16000, return_tensors='pt').input_values
        with torch.no_grad():
            return proc.batch_decode(model(x).logits.argmax(-1))[0]
    x = proc(a, sampling_rate=16000, return_tensors='pt').input_features
    with torch.no_grad():
        ids = model.generate(x, language='hi', task='transcribe', num_beams=1)
    return proc.batch_decode(ids, skip_special_tokens=True)[0]
def norm(s):  # Devanagari letters only; virama/nukta/chandrabindu loose
    return re.sub(r'[^ऀ-ॿ ]', ' ', s).replace('़', '').replace('ँ', 'ं')
def score(exp, hyp):
    e, h = norm(exp).split(), norm(hyp).split()
    E, H = ''.join(e), ''.join(h)
    eb = set(np.cumsum([len(w) for w in e])[:-1]); hb = list(np.cumsum([len(w) for w in h])[:-1])
    # char alignment H -> E (Levenshtein backtrace), map each H boundary to an E position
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
    pos.setdefault(0, 0)
    hm = [pos[b] for b in hb]
    heard = sum(1 for b in eb if any(abs(b - x) <= 1 for x in hm))
    extra = sum(1 for x in hm if all(abs(b - x) > 1 for b in eb))
    ew = norm(exp).split(); cum = list(np.cumsum([len(w) for w in ew])[:-1])
    missed = [ew[k] + '|' + ew[k + 1] for k, b in enumerate(cum) if not any(abs(b - x) <= 1 for x in hm)]
    return heard, len(eb), extra, missed
for arg in sys.argv[2:]:
    f, text = arg.split(':', 1)
    exp = to_script(text, 'deva'); hyp = hear(f)
    hd, ne, ex, missed = score(exp, hyp)
    print(json.dumps({'clip': f.split('/')[-1], 'heard': hd, 'of': ne, 'extra': ex, 'missed': missed, 'hyp': hyp}, ensure_ascii=False))
