"""Unique comma-less runs of 6+ words in DN, MN, SN, AN, with how often each occurs and its first segment id."""
import glob, json, re, collections
R = '/var/www/html/suttacentral.net/sc-data/sc_bilara_data/root/pli/ms/sutta'
PUN = re.compile(r'[,.;:?!—…’”‘“]')
cnt = collections.Counter(); first = {}
for f in sorted(glob.glob(f'{R}/**/*.json', recursive=True)):
    if not re.search(r'/sutta/(dn|mn|sn|an)/', f): continue
    for k, v in json.load(open(f)).items():
        for part in PUN.split(v):
            ws = part.split()
            if len(ws) >= 6:
                key = ' '.join(ws); cnt[key] += 1; first.setdefault(key, k)
json.dump([{'run': r, 'n': c, 'seg': first[r]} for r, c in cnt.most_common()], open('/tmp/runs4n.json', 'w'), ensure_ascii=False)
print(len(cnt), sum(cnt.values()), sum(len(r) for r in cnt))
