import json, os, sys, time, copy, urllib.request
sys.path.insert(0, '/opt/trading-bot/positions'); os.environ['POS_DIR'] = '/opt/trading-bot/positions_regr'
import pos
PD = '/opt/trading-bot/positions_regr'
d = json.load(open(PD + '/shadow.json'))
it = [x for x in d['items'] if x.get('id') == 733][0]; cf = it['cf']
K = lambda t: time.strftime('%d.%m %H:%M:%S', time.gmtime(t / 1000 + 7200)) + '.%03d' % (t % 1000)
print('recorded: t_in %s exit %.9f t_out %s stop %.9f hi %.6f lo %.6f armed_t %s trail_t %s sr_t %s' % (K(cf['t_in']), cf['exit'], K(cf['t_out']), cf['stop'], cf['hi'], cf['lo'], K(cf['armed_t']) if cf.get('armed_t') else None, K(cf['trail_t']) if cf.get('trail_t') else None, K(cf['sr_t']) if cf.get('sr_t') else None))
print('levels: entry %.9f stop0 %.9f tp %.9f be_px %.9f lock_px %.9f trail_dist %.9f R_pct %.4f be_r %s' % (cf['entry'], cf['stop0'], cf['tp'], cf['be_px'], cf['lock_px'], cf['trail_dist'], cf['R_pct'], cf.get('be_r')))
rec = []
pos.decisions.auto = lambda p, kind, old, new, t, c, **kw: rec.append((kind, old, new, t, c))
p = copy.deepcopy(cf)
for k in ('exit', 't_out', 'reason', 'net_pct', 'r_mult', 'pnl_usd', 'parts', 'rem', 'tp1_done', 'tp1_t', 'be2_done', 'be2_t', 'armed_t', 'trail_t', 'sr_t', 'mfe_pct', 'mae_pct'): p.pop(k, None)
p.update(status='open', stop=p['stop0'], armed=False, trail_act=False, hi=p['entry'], lo=p['entry'], last_t=(p['t_in'] // 60000) * 60000)
ks = pos.kl(cf['sym'], '1m', 1000, p['last_t'] + 60000)
stops = []; prev = p['stop']; n = 0
for k in ks:
    if int(k[0]) > cf['t_out']: break
    pos.step(p, k); p['last_t'] = int(k[0]); n += 1
    if p['stop'] != prev: stops.append((int(k[0]) + 60000, prev, p['stop'], float(k[2]))); prev = p['stop']
    if p['status'] != 'open': break
print('REPLAY candles %d status %s reason %s exit %.9f t_out %s | match exit %s t_out %s' % (n, p['status'], p.get('reason'), p.get('exit') or 0, K(p['t_out']) if p.get('t_out') else None, abs((p.get('exit') or 0) - cf['exit']) < 1e-12, p.get('t_out') == cf['t_out']))
for r in rec: print('DEC %s old %s new %s at %s close_px %s' % (r[0], r[1], r[2], K(r[3]), r[4]))
print('STOP MOVES total', len(stops))
for s in stops: print('  stop %s: %.9f -> %.9f (candle high %.6f)' % (K(s[0]), s[1], s[2], s[3]))
def trades(a, b):
    out = []; cur = a
    while cur < b and len(out) < 30000:
        r = json.load(urllib.request.urlopen('https://data-api.binance.vision/api/v3/aggTrades?symbol=%sUSDT&startTime=%d&endTime=%d&limit=1000' % (cf['sym'].replace('USDT', ''), cur, b), timeout=25))
        if not r: break
        out += r
        if len(r) < 1000: break
        cur = r[-1]['T'] + 1
    return out
E = cf['entry']
tr = trades(cf['t_in'] - 500, cf['t_in'] + 30000)
a = [x for x in tr if x['T'] >= cf['t_in']]
print('ENTRY paper %.9f | first trade at/after t_in %s price %s | +250ms first trade %s price %s | min in 30s %.6f max %.6f' % (E, K(a[0]['T']), a[0]['p'], K([x for x in a if x['T'] >= cf['t_in'] + 250][0]['T']), [x for x in a if x['T'] >= cf['t_in'] + 250][0]['p'], min(float(x['p']) for x in a), max(float(x['p']) for x in a)))
at = [x for x in a if float(x['p']) <= E]
print('ENTRY limit-style: first trade <= entry', (K(at[0]['T']), at[0]['p']) if at else None)
for r in rec:
    if r[0] == 'be':
        w = trades(r[3] - 60000, r[3] + 500); lv = cf['be_px']
        h = [x for x in w if float(x['p']) >= lv and x['T'] >= r[3] - 60000]
        print('BE candle %s..%s level %.9f first tick >= level: %s' % (K(r[3] - 60000), K(r[3]), lv, (K(h[0]['T']), h[0]['p']) if h else None))
# peak
hi_c = max([k for k in ks if int(k[0]) <= cf['t_out']], key=lambda k: float(k[2])); hi_t = int(hi_c[0])
w = trades(hi_t, hi_t + 60000); pk = max(w, key=lambda x: float(x['p']))
print('PEAK candle %s high %s | tick peak %s price %s' % (K(hi_t), hi_c[2], K(pk['T']), pk['p']))
# exit
w = trades(cf['t_out'] - 60000, cf['t_out']); S = cf['stop']
trg = [x for x in w if float(x['p']) <= S]
print('EXIT stop %.9f paper exit %.9f | first tick <= stop %s price %s' % (S, cf['exit'], K(trg[0]['T']), trg[0]['p']))
for lat in (0, 250, 500, 1000):
    nx = [x for x in w if x['T'] >= trg[0]['T'] + lat]
    f = float(nx[0]['p']); g = (f / E - 1) * 100
    print('  stop-market +%d ms -> fill tick %s price %.7f gross %+.2f%% net(-0.07) %+.2f%% R %+.2f' % (lat, K(nx[0]['T']), f, g, g - 0.07, (g - 0.07) / cf['R_pct']))
for lat in (250, 1000, 3000):
    ww = [float(x['p']) for x in w if trg[0]['T'] <= x['T'] <= trg[0]['T'] + lat]
    lo_ = min(ww); g = (lo_ / E - 1) * 100
    print('  WORST tick within %d ms after touch: %.7f gross %+.2f%% net %+.2f%% R %+.2f (trades %d)' % (lat, lo_, g, g - 0.07, (g - 0.07) / cf['R_pct'], len(ww)))
print('R_pct', cf['R_pct'], 'MFE R %.2f MAE R %.2f' % ((cf['hi'] / E - 1) * 100 / cf['R_pct'], (cf['lo'] / E - 1) * 100 / cf['R_pct']))
print('duration min', (cf['t_out'] - cf['t_in']) / 60000.0)
