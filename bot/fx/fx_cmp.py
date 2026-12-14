# -*- coding: utf-8 -*-
"""fx_cmp.py -- сверка цен Yahoo и брокера по общим минутам: медиана разницы (брокер - Yahoo), разброс, число минут, спред брокера. Только чтение."""
import os, sqlite3, statistics, sys, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import market
con = sqlite3.connect("file:%s?mode=ro" % market.QDB, uri=True, timeout=20)
for p in market.PAIRS:
    q = con.execute("SELECT t,c,n,sp FROM bars WHERE sym=? ORDER BY t", (p,)).fetchall()
    if not q: print(p, "нет данных брокера"); continue
    y = {r[0] // 1000: r[4] for r in market._kl_yahoo(p + "USDT", "1m", 100000)}
    d = [c - y[t] for t, c, n, sp in q if t in y]; px = q[-1][1]
    if len(d) < 5: print(p, "общих минут", len(d)); continue
    med = statistics.median(d); mad = statistics.median([abs(x - med) for x in d]); sp = sum(r[3] for r in q) / max(1, sum(r[2] for r in q))
    print("%s min=%d медиана %+.5f (%.2f пипса в %% цены %+.4f%%) разброс MAD %.5f спред брокера %.5f (%.4f%%)" % (p, len(d), med, med / px * 1e4, med / px * 100, mad, sp, sp / px * 100))
