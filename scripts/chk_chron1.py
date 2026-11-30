import json, time, subprocess
st = json.load(open('/opt/trading-bot/positions_regr/tg_chron.json'))
for k, v in st['posts'].items():
    print(k, {a: (v[a] if a not in ('tk',) else len(v[a]) - 1) for a in v if a in ('mid', 'skip', 'done', 'rev', 'seen_open', 'sig', 'tk')})
def sh(c): return subprocess.run(c, shell=True, capture_output=True, text=True).stdout
print(sh("systemctl is-active tg-chron pos-tracker-regr tg-shadow-scan chan-orders-regr tg-bot-regr live-web").replace('\n', ' '))
print(sh("journalctl -u tg-chron --since '-5min' --no-pager | grep -i -E 'ошибка|error|лимит|traceback' | cut -c1-200 | tail -5").encode('ascii', 'replace').decode())
d = json.load(open('/opt/trading-bot/positions_regr/shadow.json'))
n = 0
for it in d['items']:
    for k in ('p', 'cf'):
        p = it.get(k)
        if isinstance(p, dict) and p.get('tl'): n += 1
print('items with live tl events:', n)
