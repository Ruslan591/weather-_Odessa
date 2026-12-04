import json,datetime,collections
P='/opt/trading-bot/positions_regr/'
d=json.load(open('/opt/trading-bot/live/data/shadow_bal_trades.json'))
nk=sorted([v for v in d.values() if not v.get('kind')],key=lambda v:v['t_in'])
ts=lambda ms: datetime.datetime.fromtimestamp(ms/1000,datetime.timezone.utc).strftime('%d.%m %H:%M')
rows=[]
for l in open(P+'shadow_paths.jsonl',encoding='utf-8',errors='ignore'):
    try: rows.append(json.loads(l))
    except Exception: pass
print('rows',len(rows),'kind values',collections.Counter(str(r.get('kind')) for r in rows))
print('sample',{k:(str(v)[:60]) for k,v in rows[0].items()})
print('id range',min(int(r['id']) for r in rows),max(int(r['id']) for r in rows),'t_in range',ts(min(r['t_in'] for r in rows)),ts(max(r['t_in'] for r in rows)))
bysn={}
for r in rows: bysn.setdefault(str(r['id']),[]).append(r)
hit=collections.Counter(); out=[]
for v in nk:
    c=bysn.get(str(v['sn'])) or bysn.get(str(v['id'])) or []
    c2=[r for r in rows if str(r['sym']).upper().replace('USDT','')==str(v['sym']).upper().replace('USDT','') and r['tf']==v['tf'] and r['side']==v['side'] and abs(r['t_in']-v['t_in'])<=10*60*1000]
    k=(c2[0].get('kind') if c2 else None)
    hit[str(k)]+=1; out.append((v['sn'],v['id'],v['sym'],v['tf'],ts(v['t_in']),k,len(c),len(c2)))
print(hit)
for o in out[:40]: print(o)
cnt=collections.Counter(ts(t)[:5] for t in [json.loads(l)['t'] for l in open(P+'shadow_in.jsonl',encoding='utf-8',errors='ignore') if l.strip()])
print(sorted(cnt.items()))
