import json,os,re,collections
P='/opt/trading-bot/positions_regr/'
d=json.load(open('/opt/trading-bot/live/data/shadow_bal_trades.json'))
nk=sorted([v for v in d.values() if not v.get('kind')],key=lambda v:v['t_in'])
sns=[v['sn'] for v in nk]
hits=collections.defaultdict(lambda: collections.Counter())
for root,dirs,files in os.walk(P):
    for f in files:
        p=os.path.join(root,f)
        try:
            if os.path.getsize(p)>60e6: continue
            t=open(p,encoding='utf-8',errors='ignore').read()
        except Exception: continue
        for sn in sns[:6]:
            n=len(re.findall(r'#%d(?!\d)'%sn,t))+len(re.findall(r'\U0001F47B%d(?!\d)'%sn,t))
            if n: hits[f][sn]+=n
for f,c in sorted(hits.items()): print(f,dict(c))
# show one context
for f in list(hits)[:3]:
    t=open(os.path.join(P,f),encoding='utf-8',errors='ignore').read() if os.path.exists(os.path.join(P,f)) else ''
    m=re.search(r'#%d(?!\d)'%sns[0],t)
    if m: print('CTX',f,repr(t[max(0,m.start()-200):m.start()+400]))
