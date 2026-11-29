import json, os, shutil, importlib.util, statistics as st
PD = '/opt/trading-bot/positions_regr'
def mod(p, n):
    sp = importlib.util.spec_from_file_location(n, p); m = importlib.util.module_from_spec(sp); sp.loader.exec_module(m); return m
def run(m, tag, mods):
    td = '/tmp/lt2_' + tag; jd = td + '_jd'; shutil.rmtree(td, ignore_errors=True); shutil.rmtree(jd, ignore_errors=True); os.makedirs(td); os.makedirs(jd)
    for f in ('shadow.json', 'shadow_cfg.json'):
        if os.path.exists(PD + '/' + f): os.symlink(PD + '/' + f, td + '/' + f)
    c = json.load(open(PD + '/shadow_bal.json')); c.update(mods); json.dump(c, open(td + '/shadow_bal.json', 'w'))
    shutil.copy2('/opt/trading-bot/live/data/shadow_bal_trades.json', jd); shutil.copy2('/opt/trading-bot/live/data/fapi_filters.json', jd)
    os.environ['LEDGER_JOURNAL_DIR'] = jd
    return m.compute(td)
new = mod('/tmp/shadow_ledger_min2.py', 'n2')
def show(t, o):
    print('==', t)
    for ln in o['lines']:
        ns = [x[11] for x in ln['tl']]
        print('  %-3s bal %7.3f pnl %+6.3f (%+5.1f%%) trades %2d wins %2d | stake min %.1f avg %.1f max %.1f | risk%% avg %s max %s over %s%s' % (ln['k'], ln['bal'], ln['pnl'], 5 * ln['pnl'], ln['closed'], ln['wins'], min(ns), sum(ns) / len(ns), max(ns), ln.get('risk_avg') and round(100 * ln['risk_avg'], 2), ln.get('risk_max') and round(100 * ln['risk_max'], 2), ln.get('risk_over'), (' | need %.1f' % ln['full']['need']) if ln.get('full') else ''))
base = {'start': 20.0, 'stake_mode': 'min', 'grow': True, 'min_buf': 1.1}
show('growth without cap (as deployed now)', run(new, 'a', base))
o = run(new, 'b', dict(base, risk_cap_pct=1.0)); show('growth with risk cap 1%', o)
l2 = [l for l in o['lines'] if l['k'] == 'l2'][0]
rk = []
for x in l2['tl']:
    pass
print('l2 trades', len(l2['tl']))
# risk distribution at min stake on 20 USD deposit, l2 trades
J = json.load(open('/opt/trading-bot/live/data/shadow_bal_trades.json')); F = json.load(open('/opt/trading-bot/live/data/fapi_filters.json'))['m']
ids = set(str(x[0]) for x in l2['tl']); rs = []; dep = []
for k, r in J.items():
    if r['id'] in ids and r.get('rp') and r.get('entry'):
        n0 = new.min_notional(r['sym'], r['entry'], F, 1.1)
        if n0: rs.append(100 * n0 * (r['rp'] + 0.12) / 100 / 20.0); dep.append(n0 * (r['rp'] + 0.12))
rs.sort(); dep.sort()
print('l2 min-stake risk %% of 20$ deposit: n %d median %.2f p25 %.2f p75 %.2f max %.2f | share <=1%%: %.0f%% share >2%%: %.0f%%' % (len(rs), st.median(rs), rs[len(rs)//4], rs[3*len(rs)//4], rs[-1], 100.0 * len([x for x in rs if x <= 1.0]) / len(rs), 100.0 * len([x for x in rs if x > 2.0]) / len(rs)))
print('deposit at which min-stake risk <=1%% for 50%% / 80%% / 100%% of l2 trades: %.0f / %.0f / %.0f USD' % (dep[len(dep)//2] / 0.01, dep[int(len(dep) * 0.8)] / 0.01, dep[-1] / 0.01))
