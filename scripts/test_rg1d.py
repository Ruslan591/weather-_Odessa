import sys, os, json
sys.path.insert(0, sys.argv[1]); sys.path.insert(1, "/opt/trading-bot/positions")
import shadow_ledger as SL
o = SL.compute("/opt/trading-bot/positions_regr")
for ln in o["lines"]:
    if ln["k"].startswith(("t_4h", "t_6h", "r1d_")):
        sm = {k: (v if not isinstance(v, (list, dict)) else "[%d]" % len(v)) for k, v in ln.items() if k not in ("desc", "title", "name")}
        print(ln["k"], ascii(ln.get("num")), json.dumps(sm)[:420])
        print("   title", ascii(ln.get("title")))
