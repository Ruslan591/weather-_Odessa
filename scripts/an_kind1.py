import json,collections,datetime,os
d=json.load(open('/opt/trading-bot/live/data/shadow_bal_trades.json'))
nk=[v for v in d.values() if not v.get('kind')]
print('no kind:',len(nk), 'by tf',collections.Counter(v['tf'] for v in nk))
ts=lambda ms: datetime.datetime.fromtimestamp(ms/1000,datetime.timezone.utc).strftime('%d.%m %H:%M')
print('range',ts(min(v['t_in'] for v in nk)),ts(max(v['t_in'] for v in nk)))
ids={v['id'] for v in nk}
sh=json.load(open('/opt/trading-bot/positions_regr/shadow.json'))
items={str(x.get('id')):x for x in sh.get('items',[])}
print('items total',len(items),'no-kind ids present in shadow.json:',sum(1 for i in ids if i in items))
# bounce stats by regime for 15m,1h (known kind)
def agg(L):
    n=len(L); s=sum(t['r'] for t in L if t.get('r') is not None); w=sum(1 for t in L if (t.get('r') or 0)>0)
    return '%3d R %+6.2f win %3.0f%%'%(n,s,100.0*w/max(n,1))
print('== bounce by tf x regime (known kind) ==')
for tf in ('5m','15m','30m','1h','4h'):
    for rg in ('flat','up','down'):
        L=[v for v in d.values() if v.get('kind')=='bounce' and v['tf']==tf and v.get('rg')==rg and v.get('r') is not None]
        if L: print(tf,rg,agg(L))
# look at present items for hints
c=0
for i in sorted(ids):
    x=items.get(i)
    if x and c<3:
        c+=1; print('ITEM',i,sorted(x.keys())); print({k:(str(x[k])[:100]) for k in x if k in('kind','src','setup','rule','b1','V','Bk','call','line','side','tf','feat')})
# scan queue / paths
for fn in ('shadow_in.jsonl',):
    p='/opt/trading-bot/positions_regr/'+fn; n=0; hit=0
    for l in open(p,encoding='utf-8',errors='ignore'):
        n+=1
        try: o=json.loads(l)
        except Exception: continue
        if n==1: print(fn,'keys',sorted(o.keys())[:30])
        if str(o.get('id')) in ids: hit+=1
    print(fn,'lines',n,'hits',hit)
print(os.listdir('/opt/trading-bot/positions_regr/shadow_scan')[:12])
