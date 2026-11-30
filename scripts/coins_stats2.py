import json, os, shutil, time, importlib.util, collections
PD = '/opt/trading-bot/positions_regr'
def mod(p, n):
    sp = importlib.util.spec_from_file_location(n, p); m = importlib.util.module_from_spec(sp); sp.loader.exec_module(m); return m
L = mod('/opt/trading-bot/positions/shadow_ledger.py', 'led')
td = '/tmp/cs_td'; jd = td + '_jd'; shutil.rmtree(td, ignore_errors=True); shutil.rmtree(jd, ignore_errors=True); os.makedirs(td); os.makedirs(jd)
for f in ('shadow.json', 'shadow_cfg.json', 'shadow_bal.json'): os.symlink(PD + '/' + f, td + '/' + f)
shutil.copy2('/opt/trading-bot/live/data/shadow_bal_trades.json', jd); shutil.copy2('/opt/trading-bot/live/data/fapi_filters.json', jd)
os.environ['LEDGER_JOURNAL_DIR'] = jd
cap = []; orig = L._simulate
def rec(*a, **k):
    if len(cap) < 2: cap.append(list(a[0]))
    return orig(*a, **k)
L._simulate = rec
out = L.compute(td); F, N = cap[0], cap[1]
cfg = json.load(open(PD + '/shadow_bal.json')); start = cfg['start']; stake = cfg.get('stake', 6.0); lev = cfg.get('lev', 5); se = cfg.get('slot_eq', 2.0); ms = cfg.get('min_slots', 3); rc = cfg.get('risk_cap_pct')
print('cfg start %s grow %s risk_cap %s' % (start, cfg.get('grow'), rc))
# ---- 1) row 359
d = json.load(open(PD + '/shadow.json'))
for it in d['items']:
    if it.get('sn') == 359 or it.get('id') == 359:
        for k in ('p', 'cf'):
            p = it.get(k)
            if isinstance(p, dict) and p.get('status') == 'closed':
                n0 = L.n0_for(it.get('sym'), p.get('entry'))
                print('ROW sn %s id %s var %s sym %s side %s tf %s kind %s status %s src %s | entry %.2f exit %.2f reason %s net_pct %s r %s | n0 %.3f -> usd %.4f | t_in %s t_out %s' % (it.get('sn'), it.get('id'), it.get('var'), it.get('sym'), it.get('side'), it.get('tf'), it.get('kind'), it.get('status'), k, p['entry'], p['exit'], p.get('reason'), p.get('net_pct'), p.get('r_mult'), n0, n0 * p['net_pct'] / 100, time.strftime('%d.%m %H:%M', time.gmtime(p['t_in']/1000 + 7200)), time.strftime('%d.%m %H:%M', time.gmtime(p['t_out']/1000 + 7200))))
                print('   gross move %+.3f%% (entry->exit), costs in net: %.3f%%' % (((p['exit']/p['entry']-1)*100*(1 if p['side']=='long' else -1)), ((p['exit']/p['entry']-1)*100*(1 if p['side']=='long' else -1)) - p['net_pct']))
                print('   stop0 %.2f R_pct %s be_px %s armed %s' % (p.get('stop0', 0), p.get('R_pct'), p.get('be_px'), p.get('armed')))
                break
# ---- 2) per coin: all trades (n-line list, no line rules) at min stake; and trades taken by line l2
BIG = ['BTC', 'ETH', 'LINK', 'LTC', 'BCH', 'BNB', 'UNI', 'NEAR']
def norm(s): return str(s).upper().replace('USDT', '')
agg = collections.defaultdict(lambda: [0, 0, 0.0, 0.0, 0.0])
for r in N:
    if r.get('net_pct') is None or r.get('t_out') is None: continue
    a = agg[norm(r['sym'])]; a[0] += 1; a[1] += 1 if r['net_pct'] > 0 else 0; a[2] += r['net_pct']; a[3] += (r.get('r') or 0); a[4] += (r.get('n0') or stake) * r['net_pct'] / 100
l2 = [l for l in out['lines'] if l['k'] == 'l2'][0]
agl = collections.defaultdict(lambda: [0, 0, 0.0, 0.0, 0.0, 0.0])
for x in l2['tl']:
    if x[8] is None: continue
    a = agl[norm(x[2])]; a[0] += 1; a[1] += 1 if (x[9] or 0) > 0 else 0; a[2] += (x[9] or 0); a[3] += (x[10] or 0); a[4] += x[11] * (x[9] or 0) / 100; a[5] = max(a[5], x[11])
print('PER COIN (all trades since t0, min stake each, no line rules): coin trades wins sum_net%% sumR usd')
for c in BIG + ['ALL']:
    if c == 'ALL': t = [sum(v[i] for v in agg.values()) for i in range(5)]
    else:
        v = agg.get(c); t = v if v else [0, 0, 0, 0, 0]
    print('  %-5s trades %3d wins %3d net%% %+7.2f R %+6.2f usd %+7.3f' % (c, t[0], t[1], t[2], t[3], t[4]))
print('PER COIN in line l2 (taken, closed): coin trades wins sum_net%% sumR usd_at_ledger_stake max_stake')
for c in BIG:
    v = agl.get(c)
    if v: print('  %-5s trades %2d wins %2d net%% %+6.2f R %+5.2f usd %+7.3f maxstake %.1f' % (c, v[0], v[1], v[2], v[3], v[4], v[5]))
    else: print('  %-5s none' % c)
tt = [sum(v[i] for v in agl.values()) for i in range(5)]
print('  ALL l2 closed: trades %d wins %d net%% %+.2f R %+.2f usd %+.3f' % tuple(tt))
# ---- 3) scenarios on line l2 and l3,l1 with live cfg
sc = [('all coins', set()), ('no BTC', {'BTC'}), ('no BTC,ETH,LINK,LTC', {'BTC', 'ETH', 'LINK', 'LTC'}), ('no 8 big (BTC ETH LINK LTC BCH BNB UNI NEAR)', set(BIG))]
print('SCENARIOS start %.0f USD (min stakes, growth, risk cap): line trades wins pnl$ pnl%% avgstake maxstake riskavg%% need$' % start)
for name, ex in sc:
    T = [r for r in N if norm(r['sym']) not in ex]
    for k, osy, mside in (('l3', True, 3), ('l2', True, 2), ('l1', True, 1)):
        o = L._simulate(T, start, stake, lev, se, ms, osy, mside, bool(cfg.get('grow')), float(rc) if rc else None)
        fu = L._full(T, start, stake, lev, se, ms, osy, mside, bool(cfg.get('grow')), float(rc) if rc else None)
        ns = [x[11] for x in o['tl']] or [0]
        print('  %-44s %s trades %2d wins %2d pnl %+6.3f (%+5.1f%%) stake avg %.1f max %.1f risk %.2f%% need %.1f' % (name, k, o['closed'], o['wins'], o['pnl'], 100 * o['pnl'] / start, sum(ns) / len(ns), max(ns), o.get('risk_avg') or 0, fu['need']))
