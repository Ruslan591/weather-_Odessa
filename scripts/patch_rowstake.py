import sys
d = sys.argv[1]; ph = d + "/index.html"
h = open(ph, encoding="utf-8").read()
if "ROWSTAKE_V1" in h:
    print("ALREADY"); sys.exit(0)
a = "sg(stk*(x[9]||0)/100,3)+' $'"
assert h.count(a) == 1, "a"
h = h.replace(a, "sg((x[11]||stk)*(x[9]||0)/100,3)+' $'/*ROWSTAKE_V1*/")
b = "usdv=(p.n0||stk0)*p.net_pct/100"
assert h.count(b) == 1, "b"
h = h.replace(b, "usdv=((idS&&FL&&FL.tl&&(FL.tl.find(z=>String(z[0])===String(p.id))||[])[11])||p.n0||stk0)*p.net_pct/100")
open(ph, "w", encoding="utf-8").write(h); print("PATCHED")
