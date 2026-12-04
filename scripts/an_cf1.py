import json,datetime,collections
P='/opt/trading-bot/positions_regr/'
d=json.load(open('/opt/trading-bot/live/data/shadow_bal_trades.json'))
nk=[v for v in d.values() if not v.get('kind')]
ts=lambda ms: datetime.datetime.fromtimestamp(ms/1000,datetime.timezone.utc).strftime('%d.%m %H:%M:%S')
mx=max(v['t_in'] for v in nk); print('last no-kind t_in',mx,ts(mx),[ (v['sym'],v['sn']) for v in nk if v['t_in']==mx])
nxt=sorted(v['t_in'] for v in d.values() if v.get('kind') and v['t_in']>mx)[:3]; print('next typed',[ts(x) for x in nxt])
print('26.11 06:00:00 UTC ms =',int(datetime.datetime(2026,11,26,6,0,0,tzinfo=datetime.timezone.utc).timestamp()*1000))
sh=json.load(open(P+'shadow.json')); it=sh['items']
print('item keys',sorted(it[-1].keys()))
cut=int(datetime.datetime(2026,12,4,7,41,0,tzinfo=datetime.timezone.utc).timestamp()*1000)
def t_of(x): return x.get('t') or x.get('t_sig') or (x.get('p') or {}).get('t_in') or (x.get('cf') or {}).get('t_in') or 0
c=collections.Counter()
for x in it:
    if x.get('var') not in ('A',None): continue
    if t_of(x)>=cut: c[(x.get('kind'),x.get('status'),'cf' if (x.get('cf') or {}).get('t_in') else 'nocf', (x.get('why') or x.get('freason') or '')[:40])]+=1
print('since 07:41 UTC:'); [print(k,v) for k,v in sorted(c.items(),key=lambda kv:-kv[1])[:20]]
c2=collections.Counter((x.get('kind'),x.get('status'),'cf' if (x.get('cf') or {}).get('t_in') else 'nocf') for x in it if x.get('var') in ('A',None))
print('ALL items'); [print(k,v) for k,v in sorted(c2.items(),key=lambda kv:-kv[1])[:20]]
