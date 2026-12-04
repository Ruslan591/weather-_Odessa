import json,datetime,collections
P='/opt/trading-bot/positions_regr/'
d=json.load(open('/opt/trading-bot/live/data/shadow_bal_trades.json'))
nk=sorted([v for v in d.values() if not v.get('kind')],key=lambda v:v['t_in'])
ts=lambda ms: datetime.datetime.fromtimestamp(ms/1000,datetime.timezone.utc).strftime('%d.%m %H:%M')
S=[]
for l in open(P+'shadow_in.jsonl',encoding='utf-8',errors='ignore'):
    try: o=json.loads(l)
    except Exception: continue
    w=o.get('w') or {}; V=o.get('V') or {}; Bk=o.get('Bk') or {}
    S.append(dict(t=o['t'],tf=o.get('tf'),sym=str(w.get('sym','')).upper().replace('USDT',''),side=w.get('side'),Vc=V.get('call'),Bc=Bk.get('call'),talert=w.get('t_alert'),wid=w.get('id')))
print('scan rows',len(S))
res=collections.Counter()
for v in nk:
    sym=str(v['sym']).upper().replace('USDT','')
    c=[s for s in S if s['sym']==sym and s['tf']==v['tf'] and s['side']==v['side'] and abs(s['t']-v['t_in'])<=26*3600*1000]
    c.sort(key=lambda s:abs(s['t']-v['t_in']))
    kinds=set(('bounce' if s['Vc']=='enter' else ('break' if s['Bc']=='enter' else None)) for s in c[:3])
    best=c[0] if c else None
    k=None
    if best: k='bounce' if best['Vc']=='enter' else ('break' if best['Bc']=='enter' else None)
    res[k]+=1
    print(v['sn'],v['id'],sym,v['side'][0],v['tf'],ts(v['t_in']),'->',(ts(best['t'])+' V=%s B=%s'%(best['Vc'],best['Bc'])) if best else 'NO SCAN ROW', 'ncand',len(c), 'r',v.get('r'))
print(res)
