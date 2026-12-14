"""DG voice service: Piper voices, answers like Google TTS ({"audioContent": base64 mp3}).

Pali (voice "pratham", the default) goes through our IAST->IPA rules; translation voices (alan, norman,
kathleen: English; irina, ruslan: Russian) use Piper's own espeak phonemizer.
POST /synthesize  body: {"text": "...", "voice": "pratham", "rate": 1.0}
POST /memo        body: {"segments": [...], "voice", "rate", "delay": s, "end_delay": s, "sound": "gong.mp3"}
                  -> audio/mpeg: the lines with silences of any length between them (Memo page download;
                  Google's SSML stops at 10 s pauses)
GET  /health, /voices
GET  /offline/pali-ipa.json, /offline/pali-tts.js, /offline/commas-pi.json, /offline/<voice>.onnx(.json): what DG needs to read on the device
     with no network (web/pali-tts.js + onnxruntime-web): the rules as data, the engine, the model; for the en/ru voices
     also /offline/espeak.mjs + espeak.wasm (web/espeak) and /offline/espeak-<core|en|ru>.bin (piper's espeak-ng-data)
Reachable from the internet through Apache/Cloudflare (like Google's TTS API): CORS is open and each
client IP gets RATE_LIMIT requests per minute (CF-Connecting-IP / X-Forwarded-For).
mp3 files are cached on disk by sha1(voice + rules version + rate + text): a re-read sutta costs no CPU.
The cache is capped (--cache-mb) and also shrinks when the disk runs low (--min-free-mb): least recently
played files go first, popular suttas stay.
Voices load on first use and at most MAX_LOADED stay in memory (~130 MB each).
Usage: .venv/bin/python tts_server.py [--port 3011] [--max-loaded 3] [--cache-mb 1000] [--min-free-mb 1500]
"""
import argparse
import base64
import hashlib
import json
import os
import re
import subprocess
import tempfile
import shutil
import threading
import time
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import numpy as np
from piper import PiperVoice, SynthesisConfig

from pali_ipa import export, to_ipa, to_script, tune
from respell import en_expand, en_phonemes, export as respell_export, respell, ru_phonemes
import sys
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), 'commas'))
from build_table import add_commas

# Pauses by meaning in the 4 Nikāyas' long comma-less runs (round 66, owner 2026-12-14: «намного лучше, драматически»):
# commas the voice reads, DG's text untouched. The same table goes to the device as /offline/commas-pi.json.
COMMAS_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'commas', 'commas4n.json')
COMMAS_RAW = open(COMMAS_FILE, 'rb').read() if os.path.exists(COMMAS_FILE) else b'{}'
COMMAS = json.loads(COMMAS_RAW)
COMMAS_GZ = __import__('gzip').compress(COMMAS_RAW, 9)
COMMAS_TAG = hashlib.sha1(COMMAS_RAW).hexdigest()[:12]

RULES_VERSION = 'r81'  # bump when pali_ipa rules change, so cached mp3 are not reused (r77: Ана́тхапиндика; r79: Russian stress by context, ru_stress_ctx.json; r80: умо́м, воды́-; r81: воды́ everywhere but after a plural word)
MAX_CHARS = 2000
RATE_LIMIT = 60  # requests per client IP per minute
# id -> (model file, language, menu label). Sites build their voice menus from GET /voices (in this order; the first
# voice of a language is its default), so a voice is added, renamed or dropped here only, not in DG's voice.js.
# 'pi*' voices are fed our Pali IPA. Male voices first, then female (owner: the order of the suttas' own lists).
VOICES = {
    'pratham': ('hi_IN-pratham-medium', 'pi', 'Pratham ♂ · Piper'),
    # the owner's own voice, fine-tuned on their readings (v1, epoch 179: round 13); trained on plain to_ipa
    'dg': ('pali_dg-medium', 'pi-own', 'Cūḷa DG ♂ · beta'),
    # female Pali voice (round 44: ok 20 of 22 with pratham's rules, as they are)
    'priyamvada': ('hi_IN-priyamvada-medium', 'pi', 'Priyamvada ♀ · Piper'),
    # test only (owner 2026-11-17): pratham fine-tuned on Google's sa-IN readings in pratham's timbre (gsa run 2,
    # /root/gsa); Google's ToS: DG's own site only - never offline, never published. Fed gsa_fixes, not pratham's tune
    'gsa': ('pali_gsa-medium', 'pi-gsa', 'Pratham G ♂ · test'),
    # Miles (an English reader of the record-en script): from en_US-ryan on his own takes; replaced norman (owner 2026-10-17)
    # back to v1 (round miles5, Miles 2026-10-21: «much higher quality»; A 3 of 3): from ryan, which cuts a sentence's last
    # sound - its .onnx.json "tail" saves it (with_tail). en_miles2 (from joe, 3 h, ends whole but worse) kept in models/
    # now (2026-10-26): from kusal on miles2 (2250 ElevenLabs lines in Miles's cloned voice), 28 epochs, then ~70 more with 699
    # short lines x3 (make_en_miles_short.py, kaggle-yojanani-*): a word alone heard right 59 of 66 (whisper-small)
    'miles': ('en_miles-medium', 'en', 'Yojanāni DG ♂ · US'),  # owner: Miles in Pali, freely (yojana, plural); first = the English default (owner 2026-10-29)
    'alan': ('en_GB-alan-medium', 'en', 'Alan ♂ · UK'),
    'kathleen': ('en_US-kathleen-low', 'en', 'Kathleen ♀ · US (low)'),
    # the owner's timbre: Piper fine-tuned on his ElevenLabs PVC. h3 (2026-11-07): from denis (CC0) on data4 (1463 lines, 2.21 h),
    # 144 epochs; round 62: ok in 8 of 12 against 4 for v1 (ru_owner-medium, from ruslan, 149 epochs, 2026-11-03), line ends
    # cut-like 14 of 240 against 30 (whisper-small); its misses are still cut line ends. First = the Russian default (owner 2026-11-06)
    'dgru': ('ru_owner_h3-medium', 'ru', 'Cūḷa DG ♂'),
    # Supertonic M1 ("male 1") taught to Piper from ruslan; replaced Ruslan (owner 2026-10-17), named puriso, "man"; the Russian default 2026-10-21…11-06
    'puriso': ('ru_puriso2-medium', 'ru', 'Puriso ♂'),  # v2 (2026-10-17): retrained on M1 clips read with our stress marks
    'irina': ('ru_RU-irina-medium', 'ru', 'Irina ♀'),
}
# dgru (ru_owner) comes out ~5 dB under puriso (-30.8 vs -25.9 LUFS): brought to its level (pali-tts.js gets it in the offer).
# miles and kathleen ~12 dB under alan (-30 vs -17.6 LUFS, owner 2026-10-26: "Yojanāni sounds quiet"): as far as their peaks allow
GAIN = {'dgru': 1.75, 'miles': 3.0, 'kathleen': 3.5}
TEST_ONLY = {'gsa'}  # in the menus of test.dhamma.gift only, never offered offline
TEST_ORIGIN = 'https://test.dhamma.gift'
CACHE = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'cache', 'tts')
SENTENCE = re.compile(r'(?<=[.?!;:])\s+')
PIECE = 150  # chars: a VITS input's memory grows faster than its length (AN 11.18's 575-char line took >2 GB and OOM-killed us)


def pieces(text):
    """Sentences; a long one cut into runs of up to PIECE chars, at the run's last comma or …pe… (else between words):
    [(text, pause after it in s)]."""
    for sent in SENTENCE.split(text.strip()):
        run = []
        for w in sent.split() if len(sent) > PIECE else [sent]:
            run.append(w)
            if len(run) > 1 and len(' '.join(run)) > PIECE:
                cut = max((i for i, x in enumerate(run[:-1]) if x.endswith((',', '…'))), default=len(run) - 2)
                yield ' '.join(run[:cut + 1]), 0.15 if run[cut].endswith((',', '…')) else 0.05
                run = run[cut + 1:]
        yield ' '.join(run), 0.35


args = argparse.ArgumentParser()
args.add_argument('--port', type=int, default=3011)
args.add_argument('--host', default='127.0.0.1')
args.add_argument('--max-loaded', type=int, default=3, help='voices kept in memory (~130 MB each)')
args.add_argument('--cache-mb', type=int, default=1000, help='mp3 cache size cap')
args.add_argument('--min-free-mb', type=int, default=1500, help='shrink the cache while the disk has less free')
args = args.parse_args()
MAX_LOADED = args.max_loaded
MODELS = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'models')
# a copy without some models (the Hugging Face Space has no own voice) just serves fewer voices
VOICES = {k: v for k, v in VOICES.items() if os.path.exists(os.path.join(MODELS, v[0] + '.onnx'))}
# test only: a Sanskrit voice reading Pali in Devanagari, from deploy/sa_server.py (torch, its own venv) when DG_SA_URL is set
SA_URL = os.environ.get('DG_SA_URL')
if SA_URL:
    VOICES['sanskrit'] = ('sa-vits-rasa13', 'pi', 'Sanskrit ♂ · AI4Bharat · test')
    TEST_ONLY.add('sanskrit')
busy = threading.Semaphore(2)  # 2 vCPU: more parallel syntheses only slow each other down
loaded, load_lock = {}, threading.Lock()  # insertion order = least recently used first
hits, hits_lock = {}, threading.Lock()  # ip -> (window start minute, count)


def prune_cache(folder, cap_bytes, min_free_bytes=0):
    """Drop least recently used mp3 (mtime is refreshed on every hit) until the cache is 90% of the cap,
    and further while the disk has less than min_free_bytes free (the servers are short on space)."""
    files = []
    for name in os.listdir(folder):
        try:
            st = os.stat(os.path.join(folder, name))
            files.append((st.st_mtime, st.st_size, name))
        except FileNotFoundError:
            pass
    total = sum(f[1] for f in files)
    shortfall = max(0, min_free_bytes - shutil.disk_usage(folder).free)
    if total <= cap_bytes and not shortfall:
        return 0
    target = min(cap_bytes * 0.9, total - shortfall * 1.1)
    removed = 0
    for _, size, name in sorted(files):
        if total <= target:
            break
        try:
            os.remove(os.path.join(folder, name))
            total -= size
            removed += 1
        except FileNotFoundError:
            pass
    return removed


writes, writes_lock = 0, threading.Lock()


def note_write():
    global writes
    with writes_lock:
        writes += 1
        due = writes % 50 == 0
    if due:  # every 50 new files; listing a few thousand names is cheap
        threading.Thread(target=prune_cache, args=(CACHE, args.cache_mb * 2 ** 20, args.min_free_mb * 2 ** 20),
                         daemon=True).start()


def rate_limited(ip):
    # ponytail: fixed one-minute window in memory, reset on restart; enough for one small server
    minute = int(time.time() // 60)
    with hits_lock:
        if len(hits) > 10000:
            hits.clear()
        start, count = hits.get(ip, (minute, 0))
        count = count + 1 if start == minute else 1
        hits[ip] = (minute, count)
        return count > RATE_LIMIT
os.makedirs(CACHE, exist_ok=True)
# Who uses the service (owner 2026-11-16: «мы должны знать, кто этим пользуется»): counts only, no IPs, by day,
# what (synth:<voice>, memo, offline:<file>), the calling site (Origin/Referer host), the Android app
# (X-Requested-With: the WebView's package) and a coarse client kind. Log only, nothing is refused yet: the week of
# counts shows every real client before any key is required. usage/<day>.json, merged every minute.
USAGE_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'usage')
usage, usage_lock = {}, threading.Lock()


def ua_kind(ua):
    low = ua.lower()
    for tool in ('curl', 'wget', 'python', 'okhttp', 'node', 'axios', 'go-http', 'java', 'bot', 'spider'):
        if tool in low:
            return tool
    if 'android' in low:
        return 'android-webview' if '; wv)' in low else 'android'
    if 'iphone' in low or 'ipad' in low:
        return 'ios'
    return next((name for mark, name in (('windows', 'windows'), ('mac os', 'mac'), ('linux', 'linux')) if mark in low),
                'other' if ua else '-')


def count_use(headers, what):
    src = headers.get('origin') or headers.get('referer') or ''
    host = urllib.parse.urlsplit(src).netloc or src[:40] or '-'
    key = '|'.join((time.strftime('%Y-%m-%d'), what, host, headers.get('x-requested-with') or '-',
                    ua_kind(headers.get('user-agent') or '')))
    with usage_lock:
        usage[key] = usage.get(key, 0) + 1


def flush_usage():
    # ponytail: up to a minute of counts is lost on a restart; fine for knowing who calls
    os.makedirs(USAGE_DIR, exist_ok=True)
    while True:
        time.sleep(60)
        with usage_lock:
            batch = dict(usage)
            usage.clear()
        days = {}
        for key, n in batch.items():
            day, rest = key.split('|', 1)
            days.setdefault(day, {})[rest] = n
        for day, counts in days.items():
            path = os.path.join(USAGE_DIR, day + '.json')
            old = json.load(open(path)) if os.path.exists(path) else {}
            for rest, n in counts.items():
                old[rest] = old.get(rest, 0) + n
            tmp = path + '.tmp'
            json.dump(old, open(tmp, 'w'), indent=0, sort_keys=True)
            os.replace(tmp, path)


def get_voice(vid):
    with load_lock:
        if vid in loaded:
            loaded[vid] = loaded.pop(vid)  # mark as recently used
        else:
            while len(loaded) >= MAX_LOADED:  # evict the least recently used, the Pali voice last
                # (--max-loaded 1 on test: with only pratham loaded, every other voice failed with StopIteration)
                loaded.pop(next((v for v in loaded if v != 'pratham'), next(iter(loaded))))
            loaded[vid] = PiperVoice.load(os.path.join(MODELS, VOICES[vid][0] + '.onnx'))
        return loaded[vid]


aligned, HOP = {}, 256  # voice id -> onnx session that also gives per-phoneme durations (or None: no such file)


def align_session(vid):
    """models/<model>.align.onnx: the voice with its duration node (/Ceil) as a second output, made by
    round26.align_model(). Loaded on first use, kept."""
    with load_lock:
        if vid not in aligned:
            path = os.path.join(MODELS, VOICES[vid][0] + '.align.onnx')
            import onnxruntime  # piper's own dependency
            aligned[vid] = onnxruntime.InferenceSession(path, providers=['CPUExecutionProvider']) if os.path.exists(path) else None
        return aligned[vid]


# round 55 (the ordinals alone at a sutta's end): read after a sutta's own last word, not after itself, and steadier -
# 9 of 10 ok against 6 of 10 for round 50's "W, W."; web/pali-tts.js LONE_LEAD, LONE_NOISE: the same
LONE_LEAD, LONE_NOISE = 'ʌbʰɪnʌndˈʊntɪ ', (0.3, 0.5)  # abhinandunti


def lone_word(vid, ipa, cfg, lead=LONE_LEAD, noise=LONE_NOISE, end='.', margin=0.03):
    """A word on its own (a rule's title, a sutta's ordinal) is misread far worse than inside a sentence (round 50: alone
    0 of 6 ok, with a full stop 2 of 6): read after LONE_LEAD and cut where the model's own durations say the word starts.
    Without an align model, the full stop. An English voice may give its own lead (.onnx.json "lead", see json_extra)."""
    sess = align_session(vid)
    voice = get_voice(vid)
    if sess is None:
        return voice.phoneme_ids_to_audio(voice.phonemes_to_ids(list(ipa + end)), cfg)
    ids = voice.phonemes_to_ids(list(f'{lead}{ipa}{end}'))  # ^ _ (phoneme _)* $
    audio, dur = sess.run(None, {'input': np.array([ids], dtype=np.int64), 'input_lengths': np.array([len(ids)], dtype=np.int64),
                                 'scales': np.array([noise[0], cfg.length_scale, noise[1]], dtype=np.float32)})
    audio, dur = audio.reshape(-1), dur.reshape(-1).astype(int) * HOP
    starts = np.concatenate([[0], np.cumsum(dur)])
    first = starts[2 + 2 * sum(p in voice.config.phoneme_id_map for p in lead)]  # the word's first phoneme
    return audio[max(first - int(margin * voice.config.sample_rate), 0):].astype(np.float32)


extras = {}  # vid -> its .onnx.json "tail" and "lead" (None: none)


def json_extra(vid, key):
    """Per-voice tricks in its .onnx.json: "tail" (with_tail) and "lead" - phonemes a one- or two-word English line is
    read after, then cut right at the word (lone_word): Yojanāni on miles2 read "monks" alone as "next"; whisper-small
    heard 13 of 36 short words right alone, 21 after "the" (30 ms of it kept: "man" -> "Amen"), 31 after "the word" cut
    at 0 ms (2026-10-25)."""
    if vid not in extras:
        j = json.load(open(os.path.join(MODELS, VOICES[vid][0] + '.onnx.json'), encoding='utf-8'))
        extras[vid] = {'tail': j.get('tail'), 'lead': j.get('lead')}
    return extras[vid][key]


def with_tail(vid, ph, cfg):
    """A voice whose .onnx.json has "tail" (phonemes, e.g. " ænd") cuts a sentence's last sound (ryan's children): read
    the sentence with the tail after it and cut where the model's own durations say the tail starts (round miles5).
    web/pali-tts.js does the same offline."""
    voice, sess = get_voice(vid), align_session(vid)
    tail = json_extra(vid, 'tail')
    if not tail or sess is None:
        return voice.phoneme_ids_to_audio(voice.phonemes_to_ids(ph), cfg)
    ids = voice.phonemes_to_ids(list(ph) + list(tail))  # ^ _ (phoneme _)* $, phonemes the model lacks left out
    audio, dur = sess.run(None, {'input': np.array([ids], dtype=np.int64), 'input_lengths': np.array([len(ids)], dtype=np.int64),
                                 'scales': np.array([cfg.noise_scale, cfg.length_scale, cfg.noise_w_scale], dtype=np.float32)})
    audio, dur = audio.reshape(-1), dur.reshape(-1).astype(int) * HOP
    n = sum(p in voice.config.phoneme_id_map for p in ph) + 1  # + the tail's leading space
    a = audio[:np.concatenate([[0], np.cumsum(dur)])[2 + 2 * n]].astype(np.float32)
    fade = min(int(0.03 * voice.config.sample_rate), len(a))
    a[len(a) - fade:] *= np.linspace(1, 0, fade, dtype=np.float32)
    return a


def synth(text, vid, rate):
    pcm, sr = synth_pcm(text, vid, rate)
    return encode_mp3(pcm, sr)


# MP3 VBR ~40 kbit/s (LAME -q:a 7). Round 19, blind, the same audio: 64, 48 and ~40 sounded alike,
# 32 (Google's rate) was worse in 3 of 4 lines; ~40 is 37% less traffic and cache than the old 64 CBR.
MP3_QUALITY = '7'


def encode_mp3(pcm, sr):
    # Into a file, not a pipe: only then can ffmpeg go back and write the Xing header, without which
    # players show a wrong length for VBR and seek badly. Long silences cost next to nothing in VBR.
    with tempfile.NamedTemporaryFile(suffix='.mp3') as f:
        subprocess.run(['ffmpeg', '-loglevel', 'error', '-y', '-f', 'f32le', '-ar', str(sr), '-ac', '1', '-i', '-',
                        '-q:a', MP3_QUALITY, f.name], input=pcm.astype(np.float32).tobytes(), check=True)
        return open(f.name, 'rb').read()


def sanskrit_pcm(text, rate):
    """The test voice 'sanskrit': each piece in Devanagari (ṁ as anusvara, a full stop as danda) to deploy/sa_server.py."""
    parts, sr = [], 24000  # vits_rasa_13's own rate; the sidecar says it with every answer
    for sent, pause in pieces(text):
        deva = re.sub(r'\.(?=\s|$|”|’)', '।', to_script(sent, 'deva', final_m=False)).strip()
        if not re.search(r'[\u0900-\u097f]', deva):
            continue
        r = urllib.request.Request(SA_URL, json.dumps({'text': deva, 'rate': rate}).encode(), {'Content-Type': 'application/json'})
        with urllib.request.urlopen(r, timeout=120) as resp:
            sr = int(resp.headers['X-Sample-Rate'])
            parts += [np.frombuffer(resp.read(), dtype=np.float32), np.zeros(int(sr * pause), dtype=np.float32)]
    return (np.concatenate(parts) if parts else np.zeros(sr // 4, dtype=np.float32)), sr


GSA_END = r'(?=[\s,.;:?!]|$)'
GSA_H = re.compile('(?<=[aʌɪiʊueoː])(ˈ?)h(ˈ?)(?=[aʌɪiʊueoː])')


def gsa_fixes(ipa):
    """The gsa voice learned Google's reading, which drops a word-final short vowel (pana -> pan) and an h between
    vowels (sahagatā -> sagatā): word-final a/i/u long (the owner's own fix for Google in memo.js), that h long.
    Rounds gsa1-gsa3, round_gsa2.fixes."""
    ipa = re.sub('ʌ' + GSA_END, 'aː', ipa)
    ipa = re.sub('ɪ' + GSA_END, 'iː', ipa)
    ipa = re.sub('ʊ' + GSA_END, 'uː', ipa)
    return GSA_H.sub(lambda m: m.group(1) + 'hh' + m.group(2), ipa)


def synth_pcm(text, vid, rate):
    """Sentence by sentence (VITS degrades on very long inputs), short pauses between."""
    if vid == 'sanskrit':
        return sanskrit_pcm(text, rate)
    voice, lang = get_voice(vid), VOICES[vid][1]
    sr = voice.config.sample_rate
    # pratham: our tuned pace (length 1.15 at rate 1); own voice and translations: the recorded pace
    cfg = SynthesisConfig(length_scale=(1.15 if lang in ('pi', 'pi-gsa') else 1.0) / rate, noise_scale=0.6, noise_w_scale=0.7)
    parts = []
    if lang == 'en':  # before the sentence split, or "Ven." ends a sentence and is never expanded (owner 2026-10-17)
        text = en_expand(text)
    if lang.startswith('pi'):
        text = add_commas(text, COMMAS)
    for sent, pause in pieces(text):
        if lang.startswith('pi'):
            ipa = to_ipa(sent, full_a=True)
            ipa = tune(ipa) if lang == 'pi' else gsa_fixes(ipa) if lang == 'pi-gsa' else ipa  # pratham's fixes would only confuse the own voice
            phonemes = [list(ipa)] if ipa.strip(' ,.?!') else []
        elif lang == 'en':  # Pali words in an English translation get our phonemes (dhamma, sutta)
            phonemes = [p for p in [en_phonemes(voice, sent)] if p]
        elif lang == 'ru':  # Pali words in Cyrillic, and the soft sign espeak loses (боль, день, кровь)
            phonemes = [p for p in ru_phonemes(voice, sent) if p]
        else:
            phonemes = [p for p in voice.phonemize(respell(sent, lang)) if p]  # Pali words in a translation
        word = ipa.strip(' ,.?!:;') if lang == 'pi' else ''
        if word and word.count(' ') < 2:  # one word or two (round 56: «Idamavoca bhagavā.» alone bad, after the lead ok)
            parts.append(lone_word(vid, word, cfg))
            phonemes = []  # read
            parts.append(np.zeros(int(sr * pause), dtype=np.float32))
        lead = json_extra(vid, 'lead') if lang == 'en' else None
        if lead and len(phonemes) == 1 and len(sent.split()) < 3:
            parts.append(lone_word(vid, ''.join(phonemes[0]).strip(), cfg, lead, (cfg.noise_scale, cfg.noise_w_scale), '', 0))
            phonemes = []  # read
            parts.append(np.zeros(int(sr * pause), dtype=np.float32))
        for ph in phonemes:
            parts.append(with_tail(vid, ph, cfg) if lang in ('en', 'ru') else voice.phoneme_ids_to_audio(voice.phonemes_to_ids(ph), cfg))
        if phonemes:
            parts.append(np.zeros(int(sr * pause), dtype=np.float32))
    pcm = np.concatenate(parts) if parts else np.zeros(sr // 4, dtype=np.float32)
    if lang == 'pi-own' and np.abs(pcm).max() > 0:  # its recordings were quiet: comes out ~16 dB under pratham
        pcm = pcm * (0.9 / np.abs(pcm).max())
    return pcm * GAIN.get(vid, 1.0), sr


SOUNDS = '/var/www/html/assets/sounds'
MEMO_LIMITS = {'segments': 200, 'chars': 20000, 'delay': 3600, 'end_delay': 3600, 'speech_minutes': 30, 'minutes': 180}   # pauses in seconds


class MemoLimit(ValueError):
    """A limit the Memo page's request ran into: `code` lets the page say it in the reader's language."""
    def __init__(self, code, message, **extra):
        super().__init__(message)
        self.code, self.extra = code, extra


def human(seconds):
    m = round(seconds / 60)
    return f"{m // 60} h {m % 60} min" if m >= 60 and m % 60 else (f"{m // 60} h" if m >= 60 else f"{m} min")


def memo_mp3(segments, vid, rate, delay, end_delay, sound):
    """The Memo page's lines read one after another with `delay` seconds of silence between them, then
    an optional sound and `end_delay` of silence, as one mp3.

    Two limits, because they cost different things: SPEECH (the synthesis, CPU) at most speech_minutes,
    the WHOLE file at most minutes. Silence costs next to nothing, so it is not held in memory: it is
    fed to ffmpeg in chunks, and the pauses are known before the first word is synthesized."""
    sr = 24000 if vid == 'sanskrit' else get_voice(vid).config.sample_rate  # sa_server's rate: vits_rasa_13 is 24 kHz
    lead, last = 1.0, (end_delay if end_delay > 0 else 0)   # lead-in silence: fade-in players swallow the first syllables
    pauses = lead + last + (delay * (len(segments) - 1) if delay > 0 else 0)
    if pauses > 60 * MEMO_LIMITS['minutes']:
        raise MemoLimit('total', f"the whole recording can be {human(60 * MEMO_LIMITS['minutes'])} at most, the pauses come to {human(pauses)}", total_sec=round(pauses))
    sound_pcm = None
    if sound:
        sound_pcm = np.frombuffer(subprocess.run(
            ['ffmpeg', '-loglevel', 'error', '-i', os.path.join(SOUNDS, sound), '-f', 'f32le', '-ac', '1', '-ar', str(sr), '-'],
            capture_output=True, check=True).stdout, dtype=np.float32) * 0.6
    with tempfile.NamedTemporaryFile(suffix='.mp3') as f:
        # Into a file (not a pipe) so ffmpeg can go back and write the Xing header (see encode_mp3).
        proc = subprocess.Popen(['ffmpeg', '-loglevel', 'error', '-y', '-f', 'f32le', '-ar', str(sr), '-ac', '1', '-i', '-',
                                 '-q:a', MP3_QUALITY, f.name], stdin=subprocess.PIPE)
        try:
            def silence(seconds):
                left = int(sr * seconds)
                chunk = np.zeros(sr * 10, dtype=np.float32).tobytes()          # 10 s at a time
                while left > 0:
                    n = min(left, sr * 10)
                    proc.stdin.write(chunk if n == sr * 10 else np.zeros(n, dtype=np.float32).tobytes())
                    left -= n
            silence(lead)
            speech = 0.0
            for i, seg in enumerate(segments):
                pcm, _ = synth_pcm(seg, vid, rate)
                speech += len(pcm) / sr
                if speech > 60 * MEMO_LIMITS['speech_minutes']:
                    raise MemoLimit('speech', f"the speech itself can be {MEMO_LIMITS['speech_minutes']} min at most (the pauses do not count)")
                proc.stdin.write(pcm.astype(np.float32).tobytes())
                if i < len(segments) - 1 and delay > 0:
                    silence(delay)
            total = pauses + speech + (len(sound_pcm) / sr if sound_pcm is not None else 0)
            if total > 60 * MEMO_LIMITS['minutes']:
                raise MemoLimit('total', f"the whole recording would be {human(total)}, the limit is {human(60 * MEMO_LIMITS['minutes'])}", total_sec=round(total))
            if sound_pcm is not None:
                proc.stdin.write(sound_pcm.astype(np.float32).tobytes())
            silence(last)
            proc.stdin.close()
            if proc.wait() != 0:
                raise RuntimeError('mp3 encoding failed')
        except BaseException:
            proc.kill(); proc.wait()
            raise
        return open(f.name, 'rb').read()


# real people's voices: downloadable offline, all rights reserved (owner 2026-11-02; was CC BY-NC-SA 4.0 from 2026-10-10)
OWN_VOICES = {'dg', 'dgru', 'miles'}
# public ids for the API docs: no person's name in an id (owner 2026-11-16); the old id keeps working for DG's own
# clients (their settings and offline downloads are keyed by it)
ALIAS = {'dgen': 'miles'}  # dg + en, as dgru (owner 2026-11-16)
# piper's own espeak-ng-data, in packs a device downloads once: core with the first en/ru voice, then its language
ESPEAK_DATA = os.path.join(os.path.dirname(os.path.abspath(__import__('piper').__file__)), 'espeak-ng-data')
ESPEAK_PACKS = {'core': ['phontab', 'phonindex', 'phondata', 'intonations'],
                'en': ['en_dict', 'lang/gmw/en', 'lang/gmw/en-GB-x-rp', 'lang/gmw/en-US'],
                'ru': ['ru_dict', 'lang/zle/ru']}
_packs = {}


def espeak_pack(pack, gz=False):
    """[4-byte little-endian header length][JSON header: [[path, size], ...]][the files one after another]
    (web/voice-offline.js unpacks it into espeak's file system). gz: the same gzipped, for the wire."""
    if pack not in _packs:
        files = [(f, open(os.path.join(ESPEAK_DATA, f), 'rb').read()) for f in ESPEAK_PACKS[pack]]
        head = json.dumps([[f, len(b)] for f, b in files]).encode()
        raw = len(head).to_bytes(4, 'little') + head + b''.join(b for _, b in files)
        _packs[pack] = (raw, __import__('gzip').compress(raw, 9))
    return _packs[pack][1 if gz else 0]


class Handler(BaseHTTPRequestHandler):
    def cors(self):
        self.send_header('access-control-allow-origin', '*')
        self.send_header('access-control-allow-methods', 'GET, POST, OPTIONS')
        self.send_header('access-control-allow-headers', 'content-type')
        self.send_header('access-control-max-age', '86400')

    def reply(self, code, obj):
        body = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header('content-type', 'application/json')
        self.send_header('content-length', str(len(body)))
        self.send_header('cache-control', 'no-store')
        self.cors()
        self.end_headers()
        self.wfile.write(body)

    def do_OPTIONS(self):  # CORS preflight for JSON POSTs from other sites
        self.send_response(204)
        self.cors()
        self.end_headers()

    def client_ip(self):
        fwd = self.headers.get('cf-connecting-ip') or (self.headers.get('x-forwarded-for') or '').split(',')[0]
        return fwd.strip() or self.client_address[0]

    def do_GET(self):
        if self.path == '/health':
            return self.reply(200, {'ok': True, 'loaded': list(loaded), 'rules': RULES_VERSION})
        if self.path == '/voices':  # the menus of DG's voice.js; 'pi-own' is a Pali voice like the others
            test = self.headers.get('origin') == TEST_ORIGIN
            return self.reply(200, {'voices': [{'id': vid, 'lang': lang[:2], 'label': label}
                                               for vid, (_, lang, label) in VOICES.items() if test or vid not in TEST_ONLY]})
        if self.path.startswith('/offline/'):
            count_use(self.headers, 'offline:' + self.path[len('/offline/'):].split('?')[0][:60])
            return self.offline(self.path[len('/offline/'):])
        self.reply(404, {'error': {'message': 'not found'}})

    def offline(self, name):
        """DG offline: rules + engine + models, every voice (the owner's own ones too, 2026-10-10: CC BY-NC-SA 4.0)."""
        offered = {vid: os.path.join(MODELS, VOICES[vid][0]) for vid in VOICES if VOICES[vid][1] in ('pi', 'pi-own', 'en', 'ru') and vid not in TEST_ONLY}
        model = lambda vid: offered[vid] + '.align.onnx' if os.path.exists(offered[vid] + '.align.onnx') else offered[vid] + '.onnx'
        web = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'web')
        if name == 'pali-ipa.json':  # 'voices': a new tag tells a device its downloaded model is stale
            # 'engine': pali-tts.js's hash - a device holding an older engine fetches it again
            engine = hashlib.sha1(open(os.path.join(web, 'pali-tts.js'), 'rb').read()).hexdigest()[:12]
            return self.reply(200, {'rules': RULES_VERSION, 'engine': engine, 'data': export(), 'respell': respell_export(),
                                    'commas': {'tag': COMMAS_TAG, 'bytes': len(COMMAS_RAW), 'gz': len(COMMAS_GZ)},
                                    'espeak': {'code': sum(os.path.getsize(os.path.join(web, 'espeak', f)) for f in ('espeak.mjs', 'espeak.wasm')),
                                               'tag': str(int(max(os.path.getmtime(os.path.join(web, 'espeak', f)) for f in ('espeak.mjs', 'espeak.wasm')))),
                                               **{pack: len(espeak_pack(pack)) for pack in ESPEAK_PACKS},
                                               'gz': {pack: len(espeak_pack(pack, gz=True)) for pack in ESPEAK_PACKS}}, 'voices': {
                vid: {'label': VOICES[vid][2], 'lang': VOICES[vid][1], 'bytes': os.path.getsize(model(vid)),
                      **({'license': 'All rights reserved'} if vid in OWN_VOICES else {}), **({'gain': GAIN[vid]} if vid in GAIN else {}),
                      'tag': f'{int(os.path.getmtime(model(vid)))}'} for vid in offered}})
        m = re.fullmatch(r'([a-z]+)\.onnx(\.json)?', name)
        if name == 'commas-pi.json':  # {run: [word indices]}: web/pali-tts.js makePali(data, commas)
            return self.send_bytes(COMMAS_RAW, 'application/json', COMMAS_GZ)
        if name == 'pali-tts.js':
            path, ctype = os.path.join(web, 'pali-tts.js'), 'text/javascript'
        elif name in ('espeak.mjs', 'espeak.wasm'):
            path, ctype = os.path.join(web, 'espeak', name), 'text/javascript' if name.endswith('mjs') else 'application/wasm'
        elif re.fullmatch(r'espeak-([a-z]+)\.bin', name) and name[7:-4] in ESPEAK_PACKS:
            return self.send_bytes(espeak_pack(name[7:-4]), 'application/octet-stream', espeak_pack(name[7:-4], gz=True))
        elif m and m.group(1) in offered:
            path = offered[m.group(1)] + '.onnx.json' if m.group(2) else model(m.group(1))
            ctype = 'application/json' if m.group(2) else 'application/octet-stream'
        else:
            return self.reply(404, {'error': {'message': 'not found'}})
        self.send_response(200)
        self.send_header('content-type', ctype)
        self.send_header('content-length', str(os.path.getsize(path)))
        self.send_header('cache-control', 'no-cache')
        self.cors()
        self.end_headers()
        with open(path, 'rb') as f:
            shutil.copyfileobj(f, self.wfile, 1 << 20)

    def send_bytes(self, body, ctype, gz=None):
        if gz and 'gzip' in (self.headers.get('accept-encoding') or ''):  # the browser unpacks it (ru: 9 MB -> 5 MB)
            body = gz
        self.send_response(200)
        self.send_header('content-type', ctype)
        if body is gz:
            self.send_header('content-encoding', 'gzip')
            self.send_header('vary', 'accept-encoding')
        self.send_header('content-length', str(len(body)))
        self.send_header('cache-control', 'no-cache')
        self.cors()
        self.end_headers()
        self.wfile.write(body)

    def memo(self):
        try:
            req = json.loads(self.rfile.read(min(int(self.headers.get('content-length', 0)), 256 * 1024)))
            segs = [str(x).strip()[:MAX_CHARS] for x in req.get('segments', []) if str(x).strip()]
            vid = str(req.get('voice') or 'pratham')
            vid = ALIAS.get(vid, vid)
            rate = min(max(float(req.get('rate', 1.0)), 0.25), 3.0)
            delay = max(float(req.get('delay', 2)), 0)
            end_delay = max(float(req.get('end_delay', 0)), 0)
            sound = str(req.get('sound') or '')
        except (ValueError, TypeError):
            return self.reply(400, {'error': {'message': 'bad request'}})
        if vid not in VOICES:
            return self.reply(400, {'error': {'message': 'unknown voice'}})
        if delay > MEMO_LIMITS['delay']:
            return self.reply(413, {'error': {'code': 'interval', 'message': f"the interval between lines can be {human(MEMO_LIMITS['delay'])} at most, yours is {human(delay)}"}})
        if end_delay > MEMO_LIMITS['end_delay']:
            return self.reply(413, {'error': {'code': 'end', 'message': f"the end wait can be {human(MEMO_LIMITS['end_delay'])} at most, yours is {human(end_delay)}"}})
        if sound and (sound not in ('gong.mp3', 'tick.mp3') or not os.path.exists(os.path.join(SOUNDS, sound))):
            sound = ''
        if not segs:
            return self.reply(400, {'error': {'message': 'empty text'}})
        if len(segs) > MEMO_LIMITS['segments'] or sum(map(len, segs)) > MEMO_LIMITS['chars']:
            return self.reply(413, {'error': {'code': 'size', 'message': f"at most {MEMO_LIMITS['segments']} lines and {MEMO_LIMITS['chars']} characters"}})
        try:
            with busy:
                mp3 = memo_mp3(segs, vid, rate, delay, end_delay, sound)
        except MemoLimit as e:
            return self.reply(413, {'error': {'code': e.code, 'message': str(e), **e.extra}})
        except ValueError as e:
            return self.reply(413, {'error': {'message': str(e)}})
        self.send_response(200)
        self.send_header('content-type', 'audio/mpeg')
        self.send_header('content-length', str(len(mp3)))
        self.send_header('cache-control', 'no-store')
        self.cors()
        self.end_headers()
        self.wfile.write(mp3)

    def do_POST(self):
        if self.path == '/memo':
            # one request of many lines: counts as ten against the per-IP limit
            ip = self.client_ip()
            if any(rate_limited(ip) for _ in range(10)):
                return self.reply(429, {'error': {'message': 'Too many requests, try again shortly'}})
            count_use(self.headers, 'memo')
            return self.memo()
        if self.path != '/synthesize':
            return self.reply(404, {'error': {'message': 'not found'}})
        if rate_limited(self.client_ip()):
            return self.reply(429, {'error': {'message': 'Too many requests, try again shortly'}})
        try:
            req = json.loads(self.rfile.read(min(int(self.headers.get('content-length', 0)), 64 * 1024)))
            text = str(req.get('text', ''))[:MAX_CHARS]
            rate = min(max(float(req.get('rate', 1.0)), 0.25), 3.0)
            vid = str(req.get('voice') or 'pratham')
            vid = ALIAS.get(vid, vid)
            count_use(self.headers, 'synth:' + vid[:30])
        except (ValueError, TypeError):
            return self.reply(400, {'error': {'message': 'bad request'}})
        if vid not in VOICES:
            return self.reply(400, {'error': {'message': 'unknown voice'}})
        if not text.strip():
            return self.reply(400, {'error': {'message': 'empty text'}})
        gain = f'|g{GAIN[vid]}' if vid in GAIN else ''  # a changed gain must not replay the old mp3
        commas = COMMAS_TAG if VOICES[vid][1].startswith('pi') else ''  # a new comma table re-reads Pali only
        key = hashlib.sha1(f'{VOICES[vid][0]}|{RULES_VERSION}{commas}|{rate:.2f}|{text}{gain}'.encode()).hexdigest()
        path = os.path.join(CACHE, key + '.mp3')
        if os.path.exists(path):
            os.utime(path)  # recently played: keep it longer
        else:
            with busy:
                mp3 = synth(text, vid, rate)
            tmp = path + '.tmp'
            open(tmp, 'wb').write(mp3)
            os.replace(tmp, path)
            note_write()
        self.reply(200, {'audioContent': base64.b64encode(open(path, 'rb').read()).decode()})

    def log_message(self, fmt, *a):  # keep journald quiet: one line per synthesis is enough
        pass


prune_cache(CACHE, args.cache_mb * 2 ** 20, args.min_free_mb * 2 ** 20)
threading.Thread(target=flush_usage, daemon=True).start()
ThreadingHTTPServer((args.host, args.port), Handler).serve_forever()
