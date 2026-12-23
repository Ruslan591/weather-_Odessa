#!/usr/bin/env python3
"""Daemon: asks models on each 4h close, places orders (forex: broker demo, crypto: paper), tracks results."""
import json, re, sys, time
sys.path.insert(0, "/opt/trading-bot/strategist"); sys.path.insert(0, "/opt/trading-bot/fx")
import strategist as S
import fx_exec as F

ACCS = {"groq": "92234291", "gemini": "92234294"}
GEMINI = ["gemini-3.8-flash", "gemini-3.6-flash", "gemini-3.5-flash"]
MAXN = 4
api = F.Api()


def call(*a):
    time.sleep(0.5); return api.call(*a)


def log(*a):
    print(time.strftime("%m-%d %H:%M:%S", time.gmtime()), *a, flush=True)


def init():
    db = S.journal(); db.execute("pragma journal_mode=wal")
    db.execute("""create table if not exists trades(sid integer primary key, prov text, market text, sym text, side text, typ text,
        state text, order_id text, deal_id text, price real, stop real, take real, t integer, expire integer, t_in integer,
        fill real, t_out integer, exit real, pnl real, seen integer, err text)""")
    db.execute("create table if not exists acc(prov text primary key, t integer, balance real, equity real)")
    db.execute("create table if not exists meta(k text primary key, v text)")
    db.commit(); return db


def fx_closed():
    n = time.gmtime()
    return (n.tm_wday == 5 or (n.tm_wday == 4 and n.tm_hour >= 21) or (n.tm_wday == 6 and n.tm_hour < 21)
            or time.strftime("%m-%d", n) in ("12-25", "01-01"))


def place(db, sid, prov, market, sym, s, price):
    now = int(time.time()); side, typ = s["side"], s["order_type"]
    entry = price if typ == "market" else float(s["entry"])
    expire = now + int(min(max(float(s.get("ttl_hours") or 8), 1), 24) * 3600)
    state, oid, err = "pending", None, None
    if market == "forex":
        acc = ACCS[prov]; tk = 0.001 if sym.endswith("JPY") else 0.00001
        sl, tp = F.rnd(float(s["stop"]), tk), F.rnd(float(s["take"]), tk)
        form = {"ticker": sym, "side": side, "type": typ, "volume": 1000, "stop_loss": sl, "take_profit": tp}
        if typ != "market":
            entry = F.rnd(entry, tk); form.update(price=entry, expiration=expire)
        st, r = call("POST", "/api/v1/accounts/%s/orders" % acc, form)
        oid = (r.get("data") or {}).get("order_id") if isinstance(r, dict) else None
        if not oid: state, err = "failed", "%s %s" % (st, str(r)[:150])
    db.execute("insert into trades(sid,prov,market,sym,side,typ,state,order_id,price,stop,take,t,expire) values(?,?,?,?,?,?,?,?,?,?,?,?,?)",
               (sid, prov, market, sym, side, typ, state, oid, entry, float(s["stop"]), float(s["take"]), now, expire))
    db.execute("update trades set err=? where sid=?", (err, sid)); db.commit()
    log("order", prov, market, sym, side, typ, entry, state, err or "")


def upd(db, sid, **kw):
    db.execute("update trades set %s where sid=?" % ",".join(k + "=?" for k in kw), list(kw.values()) + [sid]); db.commit()


def protect(db, sid, acc, deal):
    sym, sl, tp = db.execute("select sym,stop,take from trades where sid=?", (sid,)).fetchone()
    tk = 0.001 if sym.endswith("JPY") else 0.00001
    st, r = call("PUT", "/api/v1/accounts/%s/deals/%s" % (acc, deal), {"stop_loss": F.rnd(sl, tk), "take_profit": F.rnd(tp, tk)})
    ok = st == 200 and isinstance(r, dict) and r.get("code") == "ok"
    log("protect", sym, deal, st, str(r)[:150])
    if not ok:
        st2, r2 = call("DELETE", "/api/v1/accounts/%s/deals/%s" % (acc, deal))
        upd(db, sid, err="stop not set (%s), close: %s" % (str(r)[:80], st2))


def sync_broker(db):
    now = int(time.time())
    for prov, acc in ACCS.items():
        st, r = call("GET", "/api/v1/accounts/%s" % acc)
        m = ((r.get("data") or {}).get("margin") or {}) if isinstance(r, dict) else {}
        if m: db.execute("insert or replace into acc values(?,?,?,?)", (prov, now, m.get("balance"), m.get("equity"))); db.commit()
        rows = db.execute("select sid,sym,side,state,order_id,deal_id,t,expire from trades where prov=? and market='forex' and state in('pending','open')", (prov,)).fetchall()
        if not rows: continue
        s1, o = call("GET", "/api/v1/accounts/%s/orders" % acc)
        since = min(x[6] for x in rows) - 600
        s2, d = call("GET", "/api/v1/accounts/%s/deals?history_from=%d&history_to=%d&limit=500" % (acc, since, now + 60))
        s3, c = call("GET", "/api/v1/accounts/%s/deals" % acc)
        if s1 != 200 or s3 != 200: continue
        orders = {x["id"] for x in o.get("data") or []}
        deals = {x["id"]: x for x in ((d.get("data") if s2 == 200 else None) or []) + (c.get("data") or [])}
        used = {x[0] for x in db.execute("select deal_id from trades where deal_id is not null")}
        for sid, sym, side, state, oid, did, t, expire in rows:
            if state == "pending":
                if oid in orders:
                    if now > expire: call("DELETE", "/api/v1/accounts/%s/orders/%s" % (acc, oid))
                    continue
                cand = [x for x in deals.values() if x.get("ticker") == sym and x.get("side") in (side, None) and x["id"] not in used]
                if cand:
                    x = cand[-1]; used.add(x["id"]); upd(db, sid, state="open", deal_id=x["id"], fill=x.get("open_price"), t_in=now); protect(db, sid, acc, x["id"])
                elif now - t > 120: upd(db, sid, state="canceled")
            elif did in deals and deals[did].get("status") == "closed":
                x = deals[did]; upd(db, sid, state="closed", exit=x.get("close_price"), pnl=x.get("profit"), t_out=now)


def sync_paper(db):
    """Crypto paper trades on Binance 1m candles. Stop is checked before take. Fee 0.1% per side."""
    for sid, sym, side, typ, state, price, stop, take, t, expire, fill, seen in db.execute(
            "select sid,sym,side,typ,state,price,stop,take,t,expire,fill,seen from trades where market='crypto' and state in('pending','open')").fetchall():
        k = 1 if side == "buy" else -1
        if state == "pending" and typ == "market":
            upd(db, sid, state="open", fill=price, t_in=t, seen=t); continue
        rows = S.http("https://api.binance.com/api/v3/klines?symbol=%sUSDT&interval=1m&startTime=%d&limit=1000" % (sym, ((seen or t) // 60 + 1) * 60000))
        for row in rows:
            ts = row[0] // 1000
            if ts + 60 > time.time(): break
            hi, lo = float(row[2]), float(row[3]); seen = ts
            if state == "pending":
                if ts > expire or not fx_closed():
                    state = "canceled"; upd(db, sid, state=state); break
                below = (typ == "limit") == (k == 1)
                if not (lo <= price if below else hi >= price): continue
                state, fill = "open", price; upd(db, sid, state=state, fill=fill, t_in=ts)
            out = stop if (lo <= stop if k == 1 else hi >= stop) else take if (hi >= take if k == 1 else lo <= take) else None
            if out:
                qty = 5.5 / fill
                upd(db, sid, state="closed", exit=out, t_out=ts, pnl=round(qty * k * (out - fill) - 0.001 * qty * (out + fill), 4)); break
        upd(db, sid, seen=seen)


def sync(db):
    for f in (sync_broker, sync_paper):
        try: f(db)
        except Exception as e: log("sync error", f.__name__, str(e)[:200])


def ask(prov, keys, text):
    models = GEMINI if prov == "gemini" else [S.MODELS[0][1]]
    for i, m in enumerate(models):
        try:
            return (m,) + S.ask(prov, m, keys[prov.upper() + "_API_KEY"], text)
        except Exception as e:
            if i == len(models) - 1: raise RuntimeError("%s: %s" % (m, str(e)[:150]))
            time.sleep(3)


def cycle(db):
    market = "crypto" if fx_closed() else "forex"
    keys = S.keys(); prices = {}

    def price_of(x):
        if x not in prices: prices[x] = S.candles("forex", x, "1h")[-1][4]
        return prices[x]

    for sym in (S.FX if market == "forex" else S.CRYPTO):
        busy = []
        for prov in ACCS:
            q = "select count(*) from trades where prov=? and market=? and state in('pending','open')"
            if db.execute(q, (prov, market)).fetchone()[0] < MAXN and not db.execute(q + " and sym=?", (prov, market, sym)).fetchone()[0]:
                busy.append(prov)
        if not busy: continue
        try:
            text, price = S.snapshot(market, sym); prices[sym] = price
        except Exception as e:
            log(sym, "data error", e); continue
        for prov in busy:
            s, raw, ti, to, model, r = {}, "", None, None, prov, 0.0
            try:
                model, raw, ti, to = ask(prov, keys, text)
                s = json.loads(re.search(r"\{.*\}", raw, re.S).group(0))
                ok, note, r = S.check(market, sym, s, price, price_of)
                status = "none" if s.get("action") == "none" else "accepted" if ok else "rejected"
            except Exception as e:
                status, note = "error", str(e)[:200]
            cur = db.execute("insert into signals values(null,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                             (int(time.time()), market, sym, prov + ":" + model, s.get("action"), s.get("side"), s.get("order_type"),
                              s.get("entry"), s.get("stop"), s.get("take"), s.get("ttl_hours"), str(s.get("cancel_if", "")),
                              str(s.get("approach", "")), str(s.get("reason", "")), price, r, status, note, ti, to, text, raw))
            db.commit(); log(sym, prov, model, status, note)
            if status == "accepted":
                try: place(db, cur.lastrowid, prov, market, sym, s, price)
                except Exception as e: log("place error", str(e)[:200])
        sync(db); time.sleep(30)


def main():
    db = init()
    while True:
        try:
            sync(db)
            slot = str(int(time.time() - 180) // 14400)      # 3 minutes after the 4h close
            last = db.execute("select v from meta where k='slot'").fetchone()
            if not last or last[0] != slot:
                db.execute("insert or replace into meta values('slot',?)", (slot,)); db.commit()
                cycle(db)
        except Exception as e:
            log("error", str(e)[:200])
        time.sleep(30)


if __name__ == "__main__":
    main()
