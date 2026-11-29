import json, urllib.request, math, collections, statistics as st
def get(u): return json.load(urllib.request.urlopen(u, timeout=25))
info = get('https://fapi.binance.com/fapi/v1/exchangeInfo')
px = {x['symbol']: float(x['price']) for x in get('https://fapi.binance.com/fapi/v1/ticker/price')}
M = {}
for s in info['symbols']:
    if s.get('quoteAsset') != 'USDT': continue
    f = {x['filterType']: x for x in s['filters']}
    M[s['symbol']] = dict(status=s['status'], ctype=s.get('contractType'), tick=float(f['PRICE_FILTER']['tickSize']), step=float(f['LOT_SIZE']['stepSize']), minq=float(f['LOT_SIZE']['minQty']), minn=float(f.get('MIN_NOTIONAL', {}).get('notional', 5)))
print('perp USDT symbols', len(M))
cnt = collections.Counter()
def norm(s):
    if not s: return None
    s = str(s).upper()
    return s if s.endswith('USDT') else s + 'USDT'
for p in json.load(open('/opt/trading-bot/positions_regr/positions.json')):
    cnt[norm(p.get('sym'))] += 1
d = json.load(open('/opt/trading-bot/positions_regr/shadow.json'))
for it in d['items']:
    for k in ('p', 'cf'):
        p = it.get(k)
        if isinstance(p, dict) and p.get('status') == 'closed': cnt[norm(p.get('sym'))] += 1; break
tot = sum(cnt.values()); print('paper trades counted', tot, 'symbols', len(cnt))
STAKE = 6.0
nof = []; nofit = []; ticks = []; rnd = []
for s, n in cnt.items():
    m = M.get(s)
    if not m or m['status'] != 'TRADING' or m['ctype'] != 'PERPETUAL':
        nof.append((s, n)); continue
    price = px.get(s)
    if not price: nof.append((s, n)); continue
    qty = STAKE / price; q = math.floor(qty / m['step'] + 1e-9) * m['step']
    ok = q >= m['minq'] and q * price >= m['minn']
    err = abs(q * price - STAKE) / STAKE * 100
    t = m['tick'] / price * 100
    ticks += [t] * n; rnd += [err] * n
    if not ok: nofit.append((s, n, m['minq'] * price, m['minn'], q * price))
print('NO USDT perpetual: %d symbols, %d trades (%.0f%%)' % (len(nof), sum(n for _, n in nof), 100.0 * sum(n for _, n in nof) / tot))
print('  top:', sorted(nof, key=lambda x: -x[1])[:12])
print('stake 6 USD does NOT fit (min qty / min notional): %d symbols, %d trades (%.0f%%)' % (len(nofit), sum(x[1] for x in nofit), 100.0 * sum(x[1] for x in nofit) / tot))
for x in sorted(nofit, key=lambda x: -x[1])[:10]: print('   %s trades %d minQty_usd %.2f minNotional %.1f qty_usd %.2f' % x)
ticks.sort(); rnd.sort()
if ticks:
    print('tick size as %% of price (weighted by trades): median %.3f p90 %.3f max %.3f' % (ticks[len(ticks)//2], ticks[int(len(ticks)*0.9)], ticks[-1]))
    print('quantity rounding error at 6 USD, %% of stake: median %.2f p90 %.2f max %.2f' % (rnd[len(rnd)//2], rnd[int(len(rnd)*0.9)], rnd[-1]))
for s in ('HAEDALUSDT', 'MMTUSDT', 'INITUSDT', 'BTCUSDT', 'XRPUSDT'):
    m = M.get(s)
    print(s, 'NO PERP' if not m else '%s tick %.8g (%.3f%%) step %.8g minQty %.8g minNotional %.1f price %.6g' % (m['status'], m['tick'], m['tick'] / px[s] * 100, m['step'], m['minq'], m['minn'], px[s]))
