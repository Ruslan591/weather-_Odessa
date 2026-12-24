#!/usr/bin/env python3
"""Page with both model accounts. Listens on localhost:18131 (SSH tunnel)."""
import json, os, sqlite3, sys, time, urllib.parse
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
sys.path.insert(0, "/opt/trading-bot/strategist"); sys.path.insert(0, "/opt/trading-bot/fx")
import strategist as S
HERE = os.path.dirname(os.path.abspath(__file__))


def rows(q, a=()):
    c = sqlite3.connect("file:" + S.DB + "?mode=ro", uri=True); c.row_factory = sqlite3.Row
    out = [dict(r) for r in c.execute(q, a)]; c.close(); return out


def hourly_only(rows):
    """Yahoo adds a last row stamped with the quote time: put it into its hour."""
    out = []
    for b in rows:
        b = dict(b, time=b["time"] // 3600 * 3600)
        if out and out[-1]["time"] == b["time"]:
            o = out[-1]; o["high"] = max(o["high"], b["high"]); o["low"] = min(o["low"], b["low"]); o["close"] = b["close"]
        else: out.append(b)
    return out


def bars(market, sym):
    if sym == "US500":
        return [{"time": int(x[0]) // 1000, "open": x[1], "high": x[2], "low": x[3], "close": x[4]} for x in S.kl(sym, "1h", 300)]
    if market == "crypto":
        r = S.http("https://api.binance.com/api/v3/klines?symbol=%sUSDT&interval=1h&limit=300" % sym)
    else:
        os.environ.setdefault("KL_CACHE_DIR", "/tmp/klcache_strat")
        import market as m
        r = m.kl(sym + "USDT", "1h", 300)
    return [{"time": int(x[0]) // 1000, "open": float(x[1]), "high": float(x[2]), "low": float(x[3]), "close": float(x[4])} for x in r]


def mid(sym):
    if sym == "US500": return S.broker_mid(sym)
    c = sqlite3.connect("file:/opt/trading-bot/positions_fx/quotes.db?mode=ro", uri=True, timeout=5)
    b, a = c.execute("select bid, ask from last where sym=?", (sym,)).fetchone(); c.close()
    return (b + a) / 2


def trades():
    """Trades with the current price and floating result of the open ones (mid price, so approximate)."""
    out = rows("select t.*, s.model, s.approach, s.reason, s.cancel_if, (select count(*) from trades x where x.sid<=t.sid) as num from trades t join signals s on s.id=t.sid order by t.sid desc")
    cache = {}
    for t in out:
        if t["state"] != "open" or not t["fill"]: continue
        try:
            key = (t["market"], t["sym"])
            if key not in cache:
                cache[key] = mid(t["sym"]) if t["market"] == "forex" else float(S.http("https://api.binance.com/api/v3/ticker/price?symbol=%sUSDT" % t["sym"])["price"])
            p, k = cache[key], 1 if t["side"] == "buy" else -1
            v = S.risk_usd(t["market"], t["sym"], t["fill"], p, mid)
            t["now"], t["float"] = p, round(v if k * (p - t["fill"]) > 0 else -v, 2)
        except Exception:
            pass
    return out


SHADOW = {}


def add_shadow(out):
    """Unfinished "without management" results, recalculated once a minute."""
    ids = {r["sid"] for r in rows("select distinct sid from manage where result in('updated','closed')")}
    for t in out:
        if t["sid"] not in ids or t["shadow"] is not None or not t["fill"] or not t["stop0"]: continue
        got = SHADOW.get(t["sid"])
        if not got or time.time() - got[0] > 60:
            try:
                got = SHADOW[t["sid"]] = (time.time(), S.shadow_calc(t["market"], t["sym"], t["side"], t["fill"], t["stop0"], t["take0"], t["t_in"], mid))
            except Exception:
                continue
        v, done = got[1]
        t["shadow" if done else "shadow_now"] = round(v, 2)
    return out


class H(BaseHTTPRequestHandler):
    def log_message(self, *a): pass

    def do_GET(self):
        u = urllib.parse.urlparse(self.path); q = dict(urllib.parse.parse_qsl(u.query)); ct = "application/json"
        try:
            if u.path == "/api":
                body = json.dumps({"acc": rows("select * from acc"), "start": S.START, "manage": rows("select * from manage order by t"), "lessons": rows("select prov,ver,upto,t,text from lessons order by ver"),
                    "trades": add_shadow(trades()),
                    "signals": rows("select id,ts,market,sym,model,action,side,entry,stop,take,approach,reason,status,note from signals order by id desc limit 150")})
            elif u.path == "/tick":
                if q["market"] == "crypto":
                    p = float(S.http("https://api.binance.com/api/v3/ticker/price?symbol=%sUSDT" % q["sym"])["price"])
                else:
                    p = mid(q["sym"])
                body = json.dumps({"price": p})
            elif u.path == "/bars":
                body = json.dumps(hourly_only(bars(q["market"], q["sym"])))
            else:
                ct, body = "text/html; charset=utf-8", open(HERE + "/index.html", encoding="utf-8").read()
            code = 200
        except Exception as e:
            code, body = 500, json.dumps({"error": str(e)[:200]})
        self.send_response(code); self.send_header("Content-Type", ct); self.end_headers(); self.wfile.write(body.encode())


ThreadingHTTPServer(("127.0.0.1", 18131), H).serve_forever()
