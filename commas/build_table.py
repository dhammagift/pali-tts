"""The comma table for the 4 Nikāyas: commas4n.json, {run: [word indices]} for every comma-less 6+ word run that gets a pause
by meaning (runs with none are left out). From sonnet4n.tsv, opus4n.tsv, gweb4n.tsv (index into runs4n.json).
add_commas(text) puts the commas into a Pali line, for the voice only (DG's text is untouched).
Usage: python3 build_table.py"""
import json, os, re

HERE = os.path.dirname(os.path.abspath(__file__))
PUN = re.compile(r'([,.;:?!—…’”‘“])')  # the same split as runs4n.py, kept so the line can be put back together


def build():
    runs = [x['run'] for x in json.load(open(f'{HERE}/runs4n.json'))]
    marks = {}
    for f in ('sonnet4n.tsv', 'opus4n.tsv', 'gweb4n.tsv'):  # later files win; ids do not overlap anyway
        for l in open(f'{HERE}/{f}'):
            p = l.rstrip('\n').split('\t')
            marks[int(p[0])] = [int(x) for x in (p[1] if len(p) > 1 else '').split(',') if x.isdigit()]
    assert len(marks) == len(runs), (len(marks), len(runs))
    table = {runs[i]: m for i, m in sorted(marks.items()) if m}
    json.dump(table, open(f'{HERE}/commas4n.json', 'w'), ensure_ascii=False, separators=(',', ':'))
    return table


def add_commas(text, table):
    out = []
    for part in PUN.split(text):
        ws = part.split()
        m = table.get(' '.join(ws)) if len(ws) >= 6 else None
        if m:
            lead, trail = part[:len(part) - len(part.lstrip())], part[len(part.rstrip()):]
            part = lead + ' '.join(w + (',' if j in m else '') for j, w in enumerate(ws)) + trail
        out.append(part)
    return ''.join(out)


if __name__ == '__main__':
    t = build()
    s = 'Seyyathāpi, bhikkhu, rañño paccantimaṁ nagaraṁ daḷhuddhāpaṁ daḷhapākāratoraṇaṁ chadvāraṁ.'
    r = add_commas(s, {'rañño paccantimaṁ nagaraṁ daḷhuddhāpaṁ daḷhapākāratoraṇaṁ chadvāraṁ': [2, 3, 4]})
    assert r == 'Seyyathāpi, bhikkhu, rañño paccantimaṁ nagaraṁ, daḷhuddhāpaṁ, daḷhapākāratoraṇaṁ, chadvāraṁ.', r
    assert add_commas('‘Short line here.’', t) == '‘Short line here.’'
    print(len(t), 'runs with commas,', os.path.getsize(f'{HERE}/commas4n.json') // 1024, 'KB')
