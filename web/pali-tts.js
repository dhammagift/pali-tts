// Pali TTS in the browser (DG offline): the same reading as tts_server.py, on the user's device.
// The rules are not copied here: makePali() takes pali_ipa.export() as data (GET /api/tts/pali-ipa.json), and this file
// is only the engine around them. check_js.py runs the corpus through Python and this file; they must agree.
// Usage: const p = makePali(data, commas);  (commas: GET /offline/commas-pi.json, optional)
// const s = await makeSpeaker(ort, p, modelBytes, modelJson); const {pcm, sr} = await s.speak(text, rate)
// Translation voices (en/ru): const t = makeTranslation(respellData, p, await loadEspeak(makeEspeakModule, files)), then
// makeSpeaker(ort, p, modelBytes, modelJson, { translation: t, lang: 'en' | 'ru' }).

export function makePali(d, commas = {}) {
  const has = (o, k) => Object.prototype.hasOwnProperty.call(o, k);
  const TOKEN = new RegExp(d.token, 'g'), WORDS = new RegExp(d.words, 'g'), PEYYALA = new RegExp(d.peyyala, 'g');
  const MONO = new RegExp(d.mono_hiatus, 'g');
  const RULES = d.rules.map(([p, r]) => [new RegExp(p, 'g'), r]);
  const PUNCT_OUT = new Set(Object.values(d.punct));

  const normalize = text => text.toLowerCase().normalize('NFC').replaceAll('ṁ', 'ṃ').replaceAll('ŋ', 'ṃ')
    .replace(PEYYALA, ', peyyāla, ').replaceAll('…', ', ');

  function wordIpa(word, stress, fullA, finalM, lang, heavyBack) {
    const prof = d.profiles[lang], full = has(prof, 'A') ? prof.A : 'ʌ';
    const toks = word.match(TOKEN) || [];
    const out = toks.map((t, i) => {
      if (has(d.vowels, t)) return ['V', t, fullA && t === 'a' ? full : has(prof, t) ? prof[t] : d.vowels[t]];
      if (t === 'ṃ') {
        const nxt = i + 1 < toks.length ? toks[i + 1][0] : '';
        return ['N', t, finalM && !nxt ? 'm' : has(d.nasal_before, nxt) ? d.nasal_before[nxt] : 'ŋ'];
      }
      return ['C', t, has(prof, t) ? prof[t] : d.cons[t]];
    });
    const cn = i => i < out.length && 'CN'.includes(out[i][0]);
    out.forEach((x, i) => { if (x[0] === 'V' && 'eo'.includes(x[1]) && cn(i + 1) && cn(i + 2)) x[2] = x[1]; });
    if (stress) {
      const vidx = out.flatMap((x, i) => x[0] === 'V' ? [i] : []);
      const heavy = vi => {
        let j = vi + 1;
        while (cn(j)) j++;
        return d.long.includes(out[vi][1]) || j - vi - 1 >= 2 || (vi + 1 < out.length && out[vi + 1][0] === 'N');
      };
      let s = null;
      if (vidx.length >= 3) {
        s = heavy(vidx.at(-2)) ? vidx.at(-2) : vidx.at(-3);
        if (heavyBack && vidx.length >= 4 && !heavy(vidx.at(-2)) && !heavy(s) && heavy(vidx.at(-4))) s = vidx.at(-4);
      } else if (vidx.length) s = vidx[0];
      if (s !== null) {
        if (out[s][1] === 'a') out[s][2] = full;
        out[s][2] = 'ˈ' + out[s][2];
      }
    }
    return out.map(x => x[2]).join('');
  }

  function toIpa(text, { stress = true, fullA = false, finalM = false, lang = 'hi', heavyBack = true } = {}) {
    const parts = [];
    for (const [tok] of normalize(text).matchAll(WORDS)) {
      if (has(d.punct, tok)) {
        if (parts.length && PUNCT_OUT.has(parts.at(-1))) continue;
        parts.push(d.punct[tok]);
      } else parts.push(wordIpa(tok, stress, fullA, finalM, lang, heavyBack));
    }
    return parts.join(' ').replace(/ ([,.?!])/g, '$1').replace(/^[ ,]+|[ ,]+$/g, '');
  }

  function tune(ipa) {
    for (const [rx, rep] of RULES) ipa = ipa.replace(rx, rep);
    return ipa.replace(MONO, (m, g1) => g1 === 'sˈoː' ? 'soːoːoː ' : g1 + ', ');
  }

  // Pauses by meaning (tts_server COMMAS, commas/build_table.add_commas): a long comma-less run of the 4 Nikāyas
  // found in the table gets its commas, for the voice only. Same split as runs4n.py.
  function addCommas(text) {
    return text.split(/([,.;:?!—…’”‘“])/).map(part => {
      const ws = part.split(/\s+/).filter(Boolean), m = ws.length >= 6 && has(commas, ws.join(' ')) ? commas[ws.join(' ')] : null;
      if (!m) return part;
      const lead = part.slice(0, part.length - part.trimStart().length), trail = part.slice(part.trimEnd().length);
      return lead + ws.map((w, j) => m.includes(j) ? w + ',' : w).join(' ') + trail;
    }).join('');
  }

  return { normalize, toIpa, tune, addCommas };
}

// Piper's espeak phonemizer (piper-tts 1.8.0 phonemize_espeak.py) on web/espeak (the same espeak-ng commit, built
// to WebAssembly). files: {path in espeak-ng-data: bytes}. makeModule: web/espeak/espeak.mjs's default export.
export async function loadEspeak(makeModule, files, moduleOpts = {}) {
  const m = await makeModule(moduleOpts);
  for (const [path, bytes] of Object.entries(files)) {
    m.FS.mkdirTree('/d/' + path.split('/').slice(0, -1).join('/'));
    m.FS.writeFile('/d/' + path, bytes);
  }
  if (m.ccall('dg_init', 'number', ['string'], ['/d']) < 0) throw new Error('espeak-ng did not start');
  function phonemize(voice, text) {  // -> sentences, each a list of phonemes (code points), as voice.phonemize
    if (m.ccall('dg_voice', 'number', ['string'], [voice]) !== 0) throw new Error('espeak-ng has no voice ' + voice);
    const t = m.stringToNewUTF8(text), r = m._dg_phonemes(t), out = m.UTF8ToString(r);
    m._free(t);
    m._free(r);
    const all = [];
    let sent = [];
    for (const line of out.slice(0, -1).split('\n')) {
      const [ph, term, end] = line.split('\t');
      // (lang) switch flags around words of another language go; punctuation stays, a clause gets a space after it
      sent.push(...(ph.replace(/\([^)]+\)/g, '') + term + ([',', ':', ';'].includes(term) ? ' ' : '')).normalize('NFD'));
      if (end === '1') {
        all.push(sent);
        sent = [];
      }
    }
    if (sent.length) all.push(sent);
    if (all.length && !all.at(-1).length) all.pop();
    return all;
  }
  return { phonemize };
}

// respell.py for the en/ru voices (Pali words inside a translation, abbreviations, the soft sign): its tables come as data
// (respell.export()), this is only the code around them. check_js.py runs translations through both.
export function makeTranslation(d, pali, espeak) {
  const has = (o, k) => Object.prototype.hasOwnProperty.call(o, k);
  const WORD = new RegExp(d.word, 'g'), HINT = new RegExp(d.en_pali_hint), RU_RX = new RegExp(d.ru_rx, 'g');
  const EN_RX = new RegExp(d.en_rx, 'g'), EN_IPA_RX = new RegExp(d.en_ipa_rx, 'g'), REF = new RegExp(d.en_ref, 'g');
  const ABBR = d.en_abbr.map(([p, full]) => [new RegExp(p, 'g'), full]), RU_WORD = new RegExp(d.ru_word, 'g');
  const PALI_WORDS = new Set(d.en_pali_words), EN_PENULT = new Set(d.en_penult), NUCLEUS = new RegExp(d.nucleus, 'g');
  const alpha = c => /\p{L}/u.test(c);  // Python's str.isalpha
  const cased = (src, out) => {
    const c = src.slice(0, 1);
    return c && c === c.toUpperCase() && c !== c.toLowerCase() ? out.slice(0, 1).toUpperCase() + out.slice(1) : out;
  };

  function respell(text, lang) {
    text = text.normalize('NFC');
    if (lang !== 'ru' && lang !== 'en') return text;
    return text.replace(WORD, w => {
      const low = w.toLowerCase();
      if (lang === 'ru') return cased(w, low.replace(RU_RX, x => d.ru_map[x]));
      if ([...low].some(c => d.pali_chars.includes(c)) || HINT.test(low)) return cased(w, low.replace(EN_RX, x => d.en_map[x]));
      return w;
    });
  }

  const known = w => PALI_WORDS.has(w) || EN_PENULT.has(w);
  const isPaliEn = low => known(low.endsWith('s') && known(low.slice(0, -1)) ? low.slice(0, -1) : low);

  function enIpa(word, us) {
    let ipa = pali.toIpa(word, { stress: !EN_PENULT.has(word), finalM: true });
    if (EN_PENULT.has(word)) {  // a name: the stress on the penult, a stressed short a full (as toIpa does)
      const v = [...ipa.matchAll(NUCLEUS)].at(-2);
      ipa = ipa.slice(0, v.index) + 'ˈ' + (v[0] === 'ə' ? 'ʌ' : v[0]) + ipa.slice(v.index + v[0].length);
    }
    ipa = ipa.replace(EN_IPA_RX, m => d.en_ipa[m]);
    ipa = ipa.replaceAll('ə', us ? 'ə' : 'ɐ').replace(/oː|o/g, us ? 'oʊ' : 'əʊ');
    return ipa.replace(/(tʃ|dʒ|[kɡtdpbmnlsvhjɹ])\1/g, '$1');
  }

  function enParts(text, us) {
    const out = [];
    let last = 0;
    for (const m of text.normalize('NFC').matchAll(WORD)) {
      const low = m[0].toLowerCase();
      if (!isPaliEn(low)) continue;
      const plural = low.endsWith('s') && known(low.slice(0, -1));
      const poss = /^['’]s\b/.test(text.slice(m.index + m[0].length));  // Ānanda's: -z, not "es" read apart
      if (m.index > last) out.push(['text', text.slice(last, m.index)]);
      const stem = plural ? low.slice(0, -1) : low;
      out.push(['ipa', enIpa(has(d.en_pali_long, stem) ? d.en_pali_long[stem] : stem, us) + (plural || poss ? 'z' : '')]);
      last = m.index + m[0].length + (poss ? 2 : 0);
    }
    if (last < text.length) out.push(['text', text.slice(last)]);
    return out;
  }

  function enExpand(text) {
    for (const [rx, full] of ABBR) text = text.replace(rx, full);
    return text.replace(REF, (m, book, a, b) => `${d.en_books[book]} ${a}` + (b ? `, ${b}` : ''));
  }

  function enPhonemes(voice, idMap, text) {
    text = enExpand(text);
    const us = voice === 'en-us';
    let seq = [];
    for (const [kind, val] of enParts(text, us)) {
      let ph = kind === 'text' ? espeak.phonemize(voice, respell(val, 'en')).flat() : [...val];
      const lead = kind === 'text' ? val.match(/^\s*([,.;:?!])/) : null;
      if (lead && (!ph.length || ph[0] !== lead[1])) ph = [lead[1], ' ', ...ph];  // espeak drops a leading pause
      if (ph.length) seq.push(...(seq.length && !',.?!;:'.includes(ph[0]) ? [' '] : []), ...ph);
    }
    seq = seq.filter((p, i) => !(p === ' ' && i && seq[i - 1] === ' '));
    return seq.filter(p => has(idMap, p));
  }

  function ruSoften(word, phonemes) {
    const out = [...phonemes];
    for (const [letter, bases] of Object.entries(d.ru_soften)) {
      if (!word.includes(letter + 'ь')) continue;
      const idx = out.flatMap((p, i) => bases.includes(p) ? [i] : []);
      const letters = [...word.matchAll(new RegExp(letter, 'g'))].map(m => m.index);
      if (idx.length !== letters.length) continue;
      for (let k = letters.length - 1; k >= 0; k--) {
        const pos = letters[k], i = idx[k];
        if (word.slice(pos + 1, pos + 2) === 'ь' && (i + 1 >= out.length || out[i + 1] !== 'ʲ')) out.splice(i + 1, 0, 'ʲ');
      }
    }
    for (let i = out.length - 4; i >= 0; i--)  // espeak's рь = r ɪ ^: rʲ, as respell.ru_soften
      if (out.slice(i, i + 4).join('|') === 'r|ʲ|ɪ|^') out.splice(i + 2, 2);
    return out;
  }

  // respell.py RU_REF / ru_refs: a sutta ref at the end of a title or sentence, 4.200 -> «4, 200»
  const ruRefs = text => text.replace(/(?<![\d.])(\d+)(?:\.(\d+))?(?:[-–](\d+))?(?=[^\p{L}\p{N}_\s]|\s*$)/gu,
    (_, a, b, c) => a + (b ? `, ${b}` : '') + (c ? ` — ${c}` : ''));
  // respell.ru_context_stress: RU_CTX (RUAccent over DG's texts) - a homograph by its neighbours, else the word alone
  function ruContextStress(text) {
    const ctx = d.ru_ctx || { word: {}, ctx: {} };
    const ms = [...text.matchAll(/[А-Яа-яЁё\u0301]+/g)];
    const low = ms.map(m => m[0].toLowerCase().replace(/\u0301/g, ''));
    let out = '', last = 0;
    ms.forEach((m, i) => {
      let w = m[0];
      if (!w.includes('\u0301') && !low[i].includes('ё')) {
        const key = `${i ? low[i - 1] : ''} ${low[i]} ${i + 1 < low.length ? low[i + 1] : ''}`;
        const form = has(ctx.ctx, key) ? ctx.ctx[key] : has(ctx.word, low[i]) ? ctx.word[low[i]] : null;
        if (form) w = cased(w, form);
      }
      out += text.slice(last, m.index) + w;
      last = m.index + m[0].length;
    });
    return out + text.slice(last);
  }
  function ruPhonemes(voice, text) {
    text = respell(ruRefs(text), 'ru').replace(new RegExp(d.ru_vsyo, 'gu'), '$1сё').replace(new RegExp(d.ru_bolsh || '(?!)', 'gu'), '$1о\u0301льш').replace(/[А-Яа-яЁё]+/g, w => has(d.ru_accent, w.toLowerCase()) ? cased(w, d.ru_accent[w.toLowerCase()]) : w)
      .replace(new RegExp(d.ru_storony || '(?!)', 'gu'), '$1тороны\u0301')  // respell.RU_STORONY: стороны́ after с/со/из...
      .replace(new RegExp(d.ru_golovy || '(?!)', 'gu'), '$1о\u0301ловы')  // respell.RU_GOLOVY: the plural го́ловы
      .replace(new RegExp(d.ru_vody || '(?!)', 'gu'), '$1оды\u0301');  // respell.RU_VODY: воды́- in a compound
    text = ruContextStress(text);
    // respell.RU_COMPOUND: a hyphenated compound is one word to espeak, so ru_stress never saw its parts: apart
    text = text.replace(/[а-яё\u0301]+(?:-[а-яё\u0301]+)+/giu, m => m.split('-').some(w => has(d.ru_stress, w.toLowerCase())) ? m.replace(/-/g, ' ') : m);
    const words = text.toLowerCase().match(RU_WORD) || [];
    const sents = espeak.phonemize(voice, text).filter(s => s.length);
    const tokens = [];
    let cur = [];
    for (const p of sents.flatMap(s => [...s, ' '])) {
      if (p !== ' ') cur.push(p);
      else {
        if (cur.length) tokens.push(cur);
        cur = [];
      }
    }
    if (tokens.filter(t => t.some(alpha)).length !== words.length) return sents;
    const fixed = new Map();
    let wi = 0;
    tokens.forEach((t, ti) => {
      if (!t.some(alpha)) return;
      const w = words[wi++];
      if (has(d.ru_stress, w)) fixed.set(ti, [...d.ru_stress[w], ...t.filter(c => !alpha(c) && !'ˈˌːʲ'.includes(c))]);
      else if (w.includes('ь')) fixed.set(ti, ruSoften(w, t));
      const f = fixed.get(ti) || t, k = f.findIndex(c => alpha(c) || c === 'ˈ');
      if (k >= 0 && f[k] === 'ˈ' && f[k + 1] === 'ɑ') fixed.set(ti, [...f.slice(0, k + 1), 'a', ...f.slice(k + 2)]);  // as respell
    });
    let ti = 0;
    return sents.map(s => {
      const out = [];
      let word = [];
      for (const p of [...s, ' ']) {
        if (p !== ' ') word.push(p);
        else {
          if (word.length) out.push(...(fixed.get(ti++) ?? word));
          word = [];
          out.push(' ');
        }
      }
      return out.slice(0, -1);
    });
  }

  // tts_server.synth_pcm's phoneme lists for one sentence of a translation
  const phonemes = (lang, voice, idMap, sent) => lang === 'en' ? [enPhonemes(voice, idMap, sent)].filter(p => p.length)
    : ruPhonemes(voice, sent).filter(p => p.length);
  return { respell, enParts, enExpand, phonemes };
}

// tts_server.synth_pcm: lang 'pi' (pratham, priyamvada), 'pi-own' (the owner's own voice: plain IPA, the recorded pace,
// no lone-word trick, brought up to the others' loudness), 'en'/'ru' (translation).
// For a 'pi' voice: sentence by sentence, 0.35 s between; a lone word read after LONE_LEAD and cut where the
// model's own durations say it starts (needs the align model: its second output is per-id frames).
const SENTENCE = /(?<=[.?!;:])\s+/;
const PIECE = 150;  // tts_server.pieces: sentences; a long one cut into runs of up to PIECE chars at the run's last comma (else between
// words), with the pause after each
export function* pieces(text) {
  for (const sent of text.trim().split(SENTENCE)) {
    let run = [];
    for (const w of sent.length > PIECE ? sent.split(/\s+/).filter(Boolean) : [sent]) {
      run.push(w);
      if (run.length > 1 && run.join(' ').length > PIECE) {
        const comma = run.slice(0, -1).findLastIndex(x => /[,…]$/.test(x)), cut = comma >= 0 ? comma : run.length - 2;
        yield [run.slice(0, cut + 1).join(' '), /[,…]$/.test(run[cut]) ? 0.15 : 0.05];
        run = run.slice(cut + 1);
      }
    }
    yield [run.join(' '), 0.35];
  }
}
const HOP = 256;

export async function makeSpeaker(ort, pali, modelBytes, modelJson, { noise = 0.6, noiseW = 0.7, translation = null, lang = 'pi', gain = 1 } = {}) {
  const session = await ort.InferenceSession.create(modelBytes, { executionProviders: ['wasm'] });
  const idMap = modelJson.phoneme_id_map, sr = modelJson.audio.sample_rate;
  const ids = chars => {
    const out = [...idMap['^'], ...idMap['_']];
    for (const c of chars) if (idMap[c]) out.push(...idMap[c], ...idMap['_']);
    return [...out, ...idMap['$']];
  };
  async function run(chars, length, [n, nW] = [noise, noiseW]) {
    const x = ids(chars);
    const r = await session.run({
      input: new ort.Tensor('int64', BigInt64Array.from(x, BigInt), [1, x.length]),
      input_lengths: new ort.Tensor('int64', BigInt64Array.from([BigInt(x.length)]), [1]),
      scales: new ort.Tensor('float32', Float32Array.from([n, length, nW]), [3]),
    });
    const [audio, dur] = session.outputNames.map(n => r[n]);
    return { audio: audio.data, dur: dur && dur.data };
  }
  // tts_server.LONE_LEAD, LONE_NOISE (round 55): after a sutta's own last word, steadier
  const LONE_LEAD = 'ʌbʰɪnʌndˈʊntɪ ', LONE_NOISE = [0.3, 0.5];
  // an English voice may give its own lead (.onnx.json "lead", tts_server.json_extra)
  async function loneWord(ipa, length, lead = LONE_LEAD, noise = LONE_NOISE, end = '.', margin = 0.03) {
    const { audio, dur } = await run([...`${lead}${ipa}${end}`], length, noise);
    if (!dur) return (await run([...ipa + end], length)).audio;
    let first = 0;
    for (let i = 0; i < 2 + 2 * [...lead].filter(c => idMap[c]).length; i++) first += Math.trunc(Number(dur[i])) * HOP;
    return audio.slice(Math.max(first - Math.trunc(margin * sr), 0));
  }
  // tts_server.with_tail: a voice whose json has "tail" cuts a sentence's last sound; read with the tail after it, cut there
  async function withTail(ph, length) {
    const tail = modelJson.tail, { audio, dur } = await run(tail ? [...ph, ...tail] : ph, length);
    if (!tail || !dur) return tail ? (await run(ph, length)).audio : audio;
    const n = [...ph].filter(c => idMap[c]).length + 1;  // ids() leaves out what the model lacks; + the tail's space
    let end = 0;
    for (let i = 0; i < 2 + 2 * n; i++) end += Math.trunc(Number(dur[i])) * HOP;
    const a = audio.slice(0, end), f = Math.min(Math.trunc(0.03 * sr), a.length);
    for (let i = 0; i < f; i++) a[a.length - f + i] *= f > 1 ? 1 - i / (f - 1) : 0;
    return a;
  }
  async function speak(text, rate = 1) {
    // pratham: our tuned pace (length 1.15 at rate 1); translations: the recorded pace
    const own = lang === 'pi-own';
    const length = (translation || own ? 1 : 1.15) / rate, parts = [];
    if (translation && lang === 'en') text = translation.enExpand(text);  // before the split, as tts_server: "Ven." ends no sentence
    if (!translation) text = pali.addCommas(text);  // before the split too: a long sentence is cut at its last comma
    for (const [sent, pause] of pieces(text)) {
      const gap = new Float32Array(Math.trunc(sr * pause));
      if (translation) {  // en/ru: the lone-word trick only for a voice with a json "lead"
        const lists = translation.phonemes(lang, modelJson.espeak.voice, idMap, sent);
        if (lang === 'en' && modelJson.lead && lists.length === 1 && sent.trim().split(/\s+/).length < 3) {
          parts.push(await loneWord([...lists[0]].join('').trim(), length, modelJson.lead, [noise, noiseW], '', 0), gap);
          continue;
        }
        for (const ph of lists) parts.push(await withTail(ph, length));
        if (lists.length) parts.push(gap);
        continue;
      }
      const raw = pali.toIpa(sent, { fullA: true }), ipa = own ? raw : pali.tune(raw);  // pratham's fixes would confuse it
      const word = own ? '' : ipa.replace(/^[ ,.?!:;]+|[ ,.?!:;]+$/g, '');
      if (word && word.split(' ').length < 3) parts.push(await loneWord(word, length), gap);
      else if (ipa.replace(/^[ ,.?!]+|[ ,.?!]+$/g, '')) parts.push((await run([...ipa], length)).audio, gap);
    }
    if (!parts.length) parts.push(new Float32Array(sr >> 2));
    const pcm = new Float32Array(parts.reduce((n, p) => n + p.length, 0));
    parts.reduce((o, p) => (pcm.set(p, o), o + p.length), 0);
    if (own) {  // its recordings were quiet: ~16 dB under pratham
      const peak = pcm.reduce((m, v) => Math.max(m, Math.abs(v)), 0);
      if (peak > 0) pcm.forEach((v, i) => { pcm[i] = v * (0.9 / peak); });
    }
    if (gain !== 1) pcm.forEach((v, i) => { pcm[i] = v * gain; });  // the service's GAIN (a quiet voice)
    return { pcm, sr };
  }
  return { speak };
}

// 16-bit mono WAV, base64: plays like the server's {audioContent} mp3 (voice.js sets the data: URL's type from it)
export function wavBase64(pcm, sr) {
  const buf = new DataView(new ArrayBuffer(44 + pcm.length * 2));
  const str = (o, s) => [...s].forEach((c, i) => buf.setUint8(o + i, c.charCodeAt(0)));
  str(0, 'RIFF'); buf.setUint32(4, 36 + pcm.length * 2, true); str(8, 'WAVEfmt ');
  buf.setUint32(16, 16, true); buf.setUint16(20, 1, true); buf.setUint16(22, 1, true);
  buf.setUint32(24, sr, true); buf.setUint32(28, sr * 2, true); buf.setUint16(32, 2, true); buf.setUint16(34, 16, true);
  str(36, 'data'); buf.setUint32(40, pcm.length * 2, true);
  pcm.forEach((v, i) => buf.setInt16(44 + i * 2, Math.max(-1, Math.min(1, v)) * 32767, true));
  const bytes = new Uint8Array(buf.buffer);
  let bin = '';
  for (let i = 0; i < bytes.length; i += 0x8000) bin += String.fromCharCode(...bytes.subarray(i, i + 0x8000));
  return btoa(bin);
}
