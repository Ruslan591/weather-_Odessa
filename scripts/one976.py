import json, time
P = "/opt/trading-bot/positions_regr/"
its = json.load(open(P + "shadow.json"))["items"]
sh = json.load(open("/opt/trading-bot/live/data/shadow_shift.json"))
for x in its:
    if str(x.get("id")) == "976" or str(x.get("sn")) == "976":
        s = (x.get("p") if x.get("status") in ("closed", "open") else x.get("cf")) or {}
        sd = 1 if s["side"] == "long" else -1; e = s["entry"]; be = s.get("be_px"); tp = s["tp"]; hi = s.get("hi"); lk = s.get("lock_px"); R = abs(e - s["stop0"])
        print("id", x.get("id"), "sn", x.get("sn"), "var", x.get("var"), "status", x.get("status"), "tf", x.get("tf"), "kind", x.get("kind"))
        print("entry", e, "stop0", s["stop0"], "R", round(R, 6), "be_px", be, "lock_px", lk, "tp", tp)
        print("hi", hi, "-> BE short by", round((be - hi) * sd, 6), "=", round((be - hi) * sd / abs(be - e) * 100, 1), "% of the way to BE;", round((be - hi) / e * 100, 3), "% of price; ticks (1e-6):", round((be - hi) * 1e6))
        print("hi as R:", round((hi - e) / R, 3), "| BE at", round((be - e) / R, 3), "R | shifted BE x0.8 =", round(e + 0.8 * (be - e), 6), "reached:", hi >= e + 0.8 * (be - e))
        print("original: reason", s.get("reason"), "net", s.get("net_pct"), "r", s.get("r_mult"), "exit", s.get("exit"), "t_hi?", time.strftime("%d.%m %H:%M", time.gmtime((s.get("t_in") or 0) / 1000)), "(utc entry)")
        print("shift row:", sh["rows"].get(str(x["id"]) + "in") or sh["rows"].get(str(x["id"]) + "cf"), "params", sh.get("params"))
