"""Round 66: the comma table for the 4 Nikāyas (commas/commas4n.json, LLM pauses by meaning, round 65 won with hand-set ones).
Six random lines, a - as now, m - with the table's commas; pratham, the site's 0.7x, blind. Sources: Sonnet, Gemini, Gemini smart, Opus.
Usage (on f3): python3 round66.py -> out/r66/; python3 build_page.py r66; deploy/publish.sh push"""
import json, os, sys
sys.path.insert(0, 'commas')
from build_table import add_commas
from round65 import mp3

OUT = 'out/r66'
SEGS = ['sn22.2:9.10', 'an5.75:6.7', 'mn19:17.1', 'mn65:31.4', 'sn55.27:7.3', 'mn146:11.1']
B = '/root/work/src/bilara-data/root/pli/ms/sutta'


def seg_text(seg):
    import glob
    sid = seg.split(':')[0]
    f = [p for p in glob.glob(f'{B}/**/{sid}_*.json', recursive=True)][0]
    return json.load(open(f))[seg].strip()


if __name__ == '__main__':
    table = json.load(open('commas/commas4n.json'))
    os.makedirs(OUT, exist_ok=True)
    phrases = []
    for seg in SEGS:
        pid, a = seg.split(':')[0], seg_text(seg)
        m = add_commas(a, table)
        assert m != a and m.replace(',', '') == a.replace(',', ''), pid  # the table changed it, commas only
        vs = []
        for vid, label, text in [('a', 'как сейчас', a), ('m', 'запятые из таблицы', m)]:
            mp3(text, f'{OUT}/{pid}.{vid}.mp3')
            vs.append({'id': vid, 'label': label, 'file': f'{pid}.{vid}.mp3', 'sent': ''})
        phrases.append({'id': pid, 'text': m, 'ipa': '', 'script': '', 'variants': vs,
                        'note': '★ лучше; ✓ норм; ✗ плохо. Текст показан с запятыми из таблицы'})
    json.dump({'round': 'r66', 'title': 'Pali TTS — раунд 66: таблица запятых по смыслу',
               'intro': 'Паузы по смыслу для 4 никай: запятые поставили модели (Sonnet, Gemini, Opus) во всех длинных местах без '
                        'запятых, 27 тыс. фраз. Шесть случайных строк, в тексте DG ничего не меняется. Два варианта вслепую, 0.7x, Pratham.',
               'sections': [{'id': 'p', 'title': 'запятые из таблицы, 0.7x', 'multi_best': False, 'phrases': phrases}]},
              open(f'{OUT}/index.json', 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    print('ok', len(phrases))
