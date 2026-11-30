import json, time, glob
PD = '/opt/trading-bot/positions_regr'
K = lambda t: time.strftime('%d.%m %H:%M:%S', time.gmtime(t / 1000 + 7200)) if t else None
FEE = None
def show(tag, p):
    e, x = p.get('entry'), p.get('exit'); side = 1 if p.get('side') == 'long' else -1
    gross = side * (x / e - 1) * 100 if (e and x) else None
    print('%s id %s sn %s sym %s %s tf %s status %s reason %s' % (tag, p.get('id'), p.get('sn'), p.get('sym'), p.get('side'), p.get('tf'), p.get('status'), p.get('reason')))
    print('   entry %s exit %s t_in %s t_out %s | gross %s net_pct %s r_mult %s pnl_usd %s stake %s lev %s R_pct %s mfe %s mae %s rem %s parts %s' % (e, x, K(p.get('t_in')), K(p.get('t_out')), None if gross is None else round(gross, 4), p.get('net_pct'), p.get('r_mult'), p.get('pnl_usd'), p.get('stake'), p.get('lev'), p.get('R_pct'), p.get('mfe_pct'), p.get('mae_pct'), p.get('rem'), p.get('parts')))
    if gross is not None and p.get('net_pct') is not None: print('   gross - net = %.4f (fees+slip)  stake*net/100 = %s' % (gross - p['net_pct'], None if p.get('stake') is None else round(p['stake'] * p['net_pct'] / 100, 4)))
ps = json.load(open(PD + '/positions.json'))
for p in ps:
    if p.get('id') == 359: show('ACCOUNT POSITION', p)
d = json.load(open(PD + '/shadow.json'))
for it in d['items']:
    if it.get('sn') == 359 or it.get('id') == 359:
        print('SHADOW item id %s sn %s sym %s var %s status %s kind %s' % (it.get('id'), it.get('sn'), it.get('sym'), it.get('var'), it.get('status'), it.get('kind')))
        for k in ('p', 'pb', 'cf'):
            if isinstance(it.get(k), dict): show('  ' + k, it[k])
# journal of ledger
j = json.load(open('/opt/trading-bot/live/data/shadow_bal_trades.json'))
for k, r in j.items():
    if str(r.get('sn')) == '359' or str(r.get('id')) == '359':
        print('LEDGER rec', k, {a: r.get(a) for a in ('id', 'sn', 'sym', 'side', 'tf', 'k', 't_in', 't_out', 'net_pct', 'r', 'entry', 'rp', 'n0')})
        n0 = r.get('n0'); print('   n0 * net/100 = %s' % (None if not n0 or r.get('net_pct') is None else round(n0 * r['net_pct'] / 100, 4)))
