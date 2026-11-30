import json, collections
PD='/opt/trading-bot/positions_regr'
d=json.load(open(PD+'/shadow.json')); it=[x for x in d['items'] if x.get('id')==733][0]; cf=it['cf']
print('cf keys', sorted(cf.keys()))
ps=json.load(open(PD+'/positions.json'))
ks=collections.Counter()
for p in ps:
    for k in p: ks[k]+=1
print('positions.json keys', sorted(ks))
part=[p for p in ps if (p.get('rem') or 1)<0.999][:2]
for p in part: print('partial example', {k: p.get(k) for k in ('id','sym','rem','tp1_done','tp1_t','be2_done','armed','armed_t','trail_t','sr_t','status','reason','stake','lev','R_pct','manual','stop_manual','stop_set_by') if k in p})
print('n positions', len(ps), 'with rem<1:', len([p for p in ps if (p.get('rem') or 1)<0.999]), 'closed', len([p for p in ps if p.get('status')=='closed']))
print('last closed', {k: ps[-1].get(k) for k in ('id','sym','side','status','stake','lev','R_pct','t_in','t_out','reason')})
