#!/usr/bin/env python3
"""Page with both model accounts. Listens on localhost:18131 (SSH tunnel)."""
import gzip, hashlib, json, os, sqlite3, sys, threading, time, urllib.parse
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
sys.path.insert(0, "/opt/trading-bot/strategist"); sys.path.insert(0, "/opt/trading-bot/fx")
import strategist as S
import status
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
    """Unfinished "without management" results come from the cache filled by shadow_loop."""
    for t in out:
        got = SHADOW.get(t["sid"])
        if got and t["shadow"] is None:
            v, done = got
            t["shadow" if done else "shadow_now"] = round(v, 2)
    return out


def shadow_loop():
    """Recalculated once a minute in the background so a page request never waits for it."""
    while True:
        try:
            for t in rows("select * from trades where shadow is null and sid in(select sid from manage where result in('updated','closed'))"):
                if not t["fill"] or not t["stop0"] or (t["sid"] in SHADOW and SHADOW[t["sid"]][1]): continue
                try:
                    SHADOW[t["sid"]] = S.shadow_calc(t["market"], t["sym"], t["side"], t["fill"], t["stop0"], t["take0"], t["t_in"], mid)
                except Exception:
                    pass
        except Exception:
            pass
        time.sleep(60)


def api(have):
    """Sends a section only if the page does not have this version yet; prices of open trades always."""
    tr = add_shadow(trades()); live = {}
    for t in tr:
        v = {k: t.pop(k) for k in ("now", "float", "shadow_now") if k in t}
        if v: live[t["sid"]] = v
    try: cal = json.load(open("/opt/trading-bot/fx/holidays_auto.json"))
    except Exception: cal = {"ok": False}
    data = {"cal": cal, "acc": rows("select * from acc"), "manage": rows("select * from manage order by t"),
            "lessons": rows("select prov,ver,upto,t,text from lessons order by ver"), "trades": tr,
            "signals": rows("select id,ts,market,sym,model,action,side,entry,stop,take,approach,reason,status,note from signals order by id desc limit 150")}
    out = {"h": {}, "live": live, "start": S.START, "since": S.T100 if S.NEW else 0}
    try: data["status"] = status.status()
    except Exception: data["status"] = None
    for k, v in data.items():
        h = out["h"][k] = hashlib.sha1(json.dumps(v, sort_keys=True).encode()).hexdigest()[:10]
        if have.get(k) != h: out[k] = v
    return out


class H(BaseHTTPRequestHandler):
    def log_message(self, *a): pass

    def do_GET(self):
        u = urllib.parse.urlparse(self.path); q = dict(urllib.parse.parse_qsl(u.query)); ct = "application/json"
        try:
            if u.path == "/api":
                body = json.dumps(api(dict(x.split(":", 1) for x in q.get("have", "").split(",") if ":" in x)), ensure_ascii=False)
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
        data = body.encode()
        self.send_response(code); self.send_header("Content-Type", ct)
        if len(data) > 1000 and "gzip" in self.headers.get("Accept-Encoding", ""):
            data = gzip.compress(data, 6); self.send_header("Content-Encoding", "gzip")
        self.send_header("Content-Length", str(len(data))); self.end_headers(); self.wfile.write(data)


threading.Thread(target=shadow_loop, daemon=True).start()
ThreadingHTTPServer(("127.0.0.1", 18131), H).serve_forever()
