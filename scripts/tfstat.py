import json, collections, sys
sys.path.insert(0, "/opt/trading-bot/positions")
P = "/opt/trading-bot/positions_regr/"
print("shadow_bal.json", open(P + "shadow_bal.json").read()[:600])
sc = json.load(open(P + "shadow_cfg.json")); print("shadow_cfg keys", {k: (v if not isinstance(v, (dict, list)) or len(str(v)) < 200 else str(v)[:200]) for k, v in sc.items()})
tr = json.load(open("/opt/trading-bot/live/data/shadow_bal_trades.json")); print("saved closed trades", len(tr))
import shadow_ledger as SL
cfg = json.load(open(P + "shadow_bal.json")); pred, _ = SL.skip_pred(cfg, sc)
b = json.load(open("/opt/trading-bot/live/data/bal_lines.json")); l4 = set(str(i) for i in b["lines"]["l2"]["ids"])
def st(rows):
    n = len(rows)
    if not n: return "n=0"
    s = sum(r["net_pct"] for r in rows); w = sum(1 for r in rows if r["net_pct"] > 0)
    g = sum(r["net_pct"] for r in rows if r["net_pct"] > 0); l = -sum(r["net_pct"] for r in rows if r["net_pct"] <= 0)
    rr = [r["r"] for r in rows if r.get("r") is not None]
    return "n=%3d sum %+7.2f avg %+.3f win %2.0f%% PF %s sumR %+.1f" % (n, s, s / n, 100 * w / n, ("%.2f" % (g / l)) if l else "inf", sum(rr))
rows = [r for r in tr.values() if r.get("net_pct") is not None]
t0 = int(cfg["t0"]); print("t0 utc", __import__("time").strftime("%F", __import__("time").gmtime(t0 / 1000)), "| first trade", min(r["t_in"] for r in rows) // 86400000 and __import__("time").strftime("%F", __import__("time").gmtime(min(r["t_in"] for r in rows) / 1000)))
for name, sel in (("ALL trades (no filter)", rows), ("after current skip rules", [r for r in rows if not pred(r.get("tf"), r.get("rg"), r.get("kind"))]), ("line 4 ids", [r for r in rows if r["id"] in l4])):
    print("\n=====", name, st(sel))
    by = collections.defaultdict(list)
    for r in sel: by[r["tf"]].append(r)
    for tf in sorted(by, key=lambda x: (len(x), x)): print(" tf", tf, st(by[tf]))
    by = collections.defaultdict(list)
    for r in sel: by[(r["tf"], r.get("kind"))].append(r)
    for k in sorted(by, key=lambda x: (len(x[0]), x[0], str(x[1]))): print("   tf/kind", k, st(by[k]))
print("\n--- by regime (all)")
by = collections.defaultdict(list)
for r in rows: by[(r["tf"], r.get("rg"))].append(r)
for k in sorted(by, key=lambda x: (len(x[0]), x[0], str(x[1]))): print("  ", k, st(by[k]))
