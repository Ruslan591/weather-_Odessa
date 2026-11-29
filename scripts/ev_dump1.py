import json, time
d = json.load(open('/opt/trading-bot/positions_regr/shadow.json'))
it = [x for x in d['items'] if x.get('sn') == 733 or x.get('id') == 733][0]
ms = lambda t: time.strftime('%m-%d %H:%M:%S', time.gmtime(t/1000)) + ('.%03d' % (t % 1000))
print('item keys', sorted(it.keys()))
for k in ('id','sn','sym','side','tf','kind','status','var','why','t0','t_sig'):
    v = it.get(k); print(k, v, ms(v) if k in ('t0','t_sig') and v else '')
print('o', json.dumps(it.get('o'), ensure_ascii=True)[:600])
print('plan', json.dumps(it.get('plan'), ensure_ascii=True)[:500])
cf = it.get('cf') or {}
print('cf keys', sorted(cf.keys()))
for k in ('t_in','t_out','entry','exit','stop0','stop','tp','reason','net_pct','r_mult','armed','last_t','hi','lo','be_px','lock_px','trail_dist','R_pct'):
    v = cf.get(k)
    if v is not None: print(' cf.%s = %s %s' % (k, v, ('(' + ms(v) + ')') if k in ('t_in','t_out','last_t') else ''))
for nm in ('ev',):
    e = it.get(nm) or []
    print('ev (item) n', len(e))
    for x in e[:40]: print('  ', json.dumps(x, ensure_ascii=True)[:260])
e2 = cf.get('ev') or []
print('cf.ev n', len(e2))
for x in e2[:40]: print('  ', json.dumps(x, ensure_ascii=True)[:260])
print('cf other lists:', [(k, len(v)) for k, v in cf.items() if isinstance(v, list)])
