import json, glob, os, time, urllib.request
paths = glob.glob('/opt/trading-bot/positions*/shadow.json') + glob.glob('/opt/trading-bot/live/data/shadow.json')
print('files', paths)
hit = None
for f in paths:
    try: d = json.load(open(f))
    except Exception as e: print('err', f, e); continue
    for it in d.get('items', []):
        if it.get('sn') == 733 or it.get('id') == 733 or str(it.get('sn')) == '733':
            hit = (f, it); break
    if hit: break
if not hit:
    print('S733 not found'); raise SystemExit
f, it = hit
print('file', f)
print('keys', sorted(it.keys()))
p = it.get('p') or {}
for k in ['id','sym','side','tf','kind','status','t_in','t_out','entry','exit','stop0','stop','tp','R','R_pct','reason','net_pct','r_mult','armed','trail_act','trail_dist','fee_in','fee_tp','hi','lo','mfe_pct','mae_pct','last_t','be_px','lock_px','lock_pct','tp1_done','rem']:
    if k in p: print(k, p[k])
ms = lambda t: time.strftime('%m-%d %H:%M:%S', time.gmtime(t/1000))
for k in ['t_in','t_out']:
    if p.get(k): print(k, ms(p[k]))
sh = p.get('sw_hist') or []
print('sw_hist n', len(sh)); 
for x in sh[-25:]: print('sw', x)
eh = p.get('ext_hist') or []
print('ext_hist n', len(eh))
for x in eh[-8:]: print('ext', x)
sym = p.get('sym') or it.get('sym')
if sym and not sym.endswith('USDT'): sym += 'USDT'
if p.get('t_out'):
    t0 = p['t_out'] - 20*60000
    u = 'https://data-api.binance.vision/api/v3/klines?symbol=%s&interval=1m&limit=45&startTime=%d' % (sym, t0)
    k = json.load(urllib.request.urlopen(u, timeout=20))
    print('1m candles around exit (t_open o h l c vol quote)')
    for c in k: print(ms(int(c[0])), c[1], c[2], c[3], c[4], round(float(c[5])), round(float(c[7]),1))
