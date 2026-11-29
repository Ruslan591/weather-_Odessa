import sys
d = sys.argv[1]
pw = d + "/live_web.py"; ph = d + "/index.html"
s = open(pw, encoding="utf-8").read(); h = open(ph, encoding="utf-8").read()
if "LEDMIN_V1" in s or "LEDMIN_V1" in h:
    print("ALREADY"); sys.exit(0)
a = "# SHLIVE_V1: живой стоп тени для графика\n"
assert s.count(a) == 1, "a"
s = s.replace(a, a + '        try: r["n0"] = SL.n0_for(i.get("sym"), r.get("entry")) if SL else None   # LEDMIN_V1: минимальный нотионал монеты для строки списка\n        except Exception: r["n0"] = None\n')
b = "u+=stk*mv/100;"
assert h.count(b) == 1, "b"
h = h.replace(b, "u+=(o.n||stk)*mv/100;")
c = "' $ (баланс на момент запуска '+dts(BL.t0)+', не меняется) · ставка '+BL.stake+' $ ×'+BL.lev+' · слотов max('"
assert h.count(c) == 1, "c"
h = h.replace(c, "' $ ('+(BL.mode==='min'?'стартовый депозит, пересчёт сделок с '+dts(BL.t0):'баланс на момент запуска '+dts(BL.t0)+', не меняется')+') · ставка '+(BL.mode==='min'?'минимум биржи по каждой монете (+'+Math.round(((BL.min_buf||1.1)-1)*100)+'% запас)'+(BL.grow?', растёт пропорционально балансу':''):BL.stake+' $')+' ×'+BL.lev+' · слотов max(' /*LEDMIN_V1*/")
e1 = "usdv=stk0*p.net_pct/100;"
assert h.count(e1) == 1, "e1"
h = h.replace(e1, "usdv=(p.n0||stk0)*p.net_pct/100;")
e2 = "usdv=stk0*(((cu/p.entry-1)*s*100)-0.04)/100;"
assert h.count(e2) == 1, "e2"
h = h.replace(e2, "usdv=(p.n0||stk0)*(((cu/p.entry-1)*s*100)-0.04)/100;")
open(pw, "w", encoding="utf-8").write(s); open(ph, "w", encoding="utf-8").write(h)
print("PATCHED")
