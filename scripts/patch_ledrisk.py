import sys
d = sys.argv[1]; ph = d + "/index.html"
h = open(ph, encoding="utf-8").read()
if "LEDRISK_V1" in h:
    print("ALREADY"); sys.exit(0)
a = "(BL.grow?', растёт пропорционально балансу':'')"
assert h.count(a) == 1, "a"
h = h.replace(a, "(BL.grow?', растёт пропорционально балансу':'')+(BL.risk_cap?' (не выше риска '+BL.risk_cap+'% баланса на сделку)':'')")
b = "c.append(h('div','mut small','сделок '+L.closed+' (плюс '+L.wins+')'"
assert h.count(b) == 1, "b"
h = h.replace(b, "if(L.risk_avg!=null)c.append(h('div','mut small','риск на сделку (потеря по стопу с комиссиями, % баланса на входе): средний '+L.risk_avg.toFixed(2)+'%, максимум '+L.risk_max.toFixed(2)+'%'+(BL.risk_cap?' · выше '+BL.risk_cap+'% (мельче минимума биржи не бывает): '+L.risk_over+' из '+L.taken:'')));/*LEDRISK_V1*/\n      " + b)
open(ph, "w", encoding="utf-8").write(h); print("PATCHED")
