#!/usr/bin/env python3
"""Daemon: asks models on each 4h close, places orders (forex: broker demo, crypto: paper), tracks results."""
import fcntl, multiprocessing
import datetime, json, queue, re, sqlite3, sys, threading, time
from zoneinfo import ZoneInfo
sys.path.insert(0, "/opt/trading-bot/strategist"); sys.path.insert(0, "/opt/trading-bot/fx")
import strategist as S
import haiku as HK
import fx_exec as F

ACCS = {"groq": "92234291", "gemini": "92234294", "gemini2": "92234292", "qwen": "92234293"}
# every Gemini participant has its own model and account; the older flash models are a shared backup
BACKUP = ["gemini-3.6-flash", "gemini-3.5-flash", "gemini-3.8-flash"]
CHAIN = {"gemini": ["gemini-helium"] + BACKUP, "gemini2": ["gemini-4-hydrogen"] + BACKUP}
PAPER = []      # participants without a broker account (paper crypto only)


def is_gem(prov): return prov.startswith("gemini")


GROQ = {"groq": S.MODELS[0][1], "qwen": "qwen/qwen3.8-27b"}      # Groq limits are counted per model


def provs(market): return list(ACCS) + (PAPER if market == "crypto" else [])


# Temporary (Groq daily token quota): until this moment qwen looks only at the symbols where GPT has just placed a trade.




# Groq gives qwen 200K tokens a day: it looks for entries on 5 symbols only (open trades are managed on any).
QWEN_SYMS = "EURUSD GBPUSD USDJPY AUDUSD US500 SOL XRP ZEC NEAR HYPE".split()


def watches(prov, sym): return prov != "qwen" or sym in QWEN_SYMS
MAXN = S.MAX_OPEN if S.NEW else 4
api = F.Api()


API = threading.Lock()


def call(*a):
    with API:
        time.sleep(0.5); return api.call(*a)


def log(*a):
    print(time.strftime("%m-%d %H:%M:%S", time.gmtime()), *a, flush=True)


def init():
    db = S.journal(); db.execute("pragma busy_timeout=60000"); db.execute("pragma journal_mode=wal")
    db.execute("""create table if not exists trades(sid integer primary key, prov text, market text, sym text, side text, typ text,
        state text, order_id text, deal_id text, price real, stop real, take real, t integer, expire integer, t_in integer,
        fill real, t_out integer, exit real, pnl real, seen integer, err text)""")
    db.execute("create table if not exists acc(prov text primary key, t integer, balance real, equity real)")
    db.execute("create table if not exists lessons(prov text, ver integer, upto integer, t integer, model text, text text)")
    db.execute("create table if not exists manage(t integer, sid integer, model text, result text, stop real, take real, price real, note text)")
    for c in ("stop0", "take0", "shadow"):
        if c not in [x[1] for x in db.execute("pragma table_info(trades)")]: db.execute("alter table trades add column %s real" % c)
    db.execute("create table if not exists meta(k text primary key, v text)")
    db.commit(); return db


SRV = ZoneInfo("Europe/Athens")          # broker server time
HOURS = {"US500": (3 * 60, 23 * 60 + 15)}  # trading hours in server minutes, Monday to Friday
DAY = (15, 23 * 60 + 55)                   # currency pairs


def cal(sym=None):
    """Holiday closures (UTC): the broker's announcements plus holidays.json."""
    import sys
    if "/opt/trading-bot/fx" not in sys.path: sys.path.append("/opt/trading-bot/fx")
    import fx_sched
    return fx_sched.closures("us500" if sym == "US500" else "closures")


def server_minutes(now):
    d = datetime.datetime.fromtimestamp(now, SRV)
    return d.weekday(), d.hour * 60 + d.minute


def sym_open(sym, now=None):
    now = now or time.time(); wd, m = server_minutes(now); a, b = HOURS.get(sym, DAY)
    return wd < 5 and a <= m < b and not any(x <= now < y for x, y in cal(sym))


def window(sym, now):
    """(no new entries, close trades, close only those in profit) for this symbol."""
    utc = datetime.timezone.utc
    d = datetime.datetime.fromtimestamp(now, utc); hm = d.hour * 60 + d.minute
    early = [s for s in (datetime.datetime.fromtimestamp(x, utc) for x, _ in cal(sym)) if s.date() == d.date() and s.hour >= 12]
    if early:                                              # day before a holiday
        s = min(early); pc = min(16 * 60, s.hour * 60 + s.minute - 120)        # 18:00 Odessa, or 2 h before the close
        return hm >= pc - 60, hm >= pc, pc <= hm < pc + 60     # losing trades get one more hour
    if sym == "US500":                                     # closes every day at 23:15 server
        m = server_minutes(now)[1]
        return m >= 22 * 60 + 15, 22 * 60 + 55 <= m < 23 * 60 + 15, False
    ny = d.astimezone(ZoneInfo("America/New_York")); m = ny.hour * 60 + ny.minute   # rollover is 17:00 New York
    return 900 <= m < 1080, 1000 <= m < 1020, False        # 15:00-18:00 / 16:40-17:00


def rollover(entry=False, now=None, sym=None):
    w = window(sym, now or time.time())
    return w[0] if entry else w[1]


def flatten(db, now=None):
    now = now or time.time()
    for sid, prov, sym, side, fill, state, oid, deal in db.execute(
            "select sid,prov,sym,side,fill,state,order_id,deal_id from trades where market='forex' and state in('pending','open')").fetchall():
        _, close, only_profit = window(sym, now)
        if not close: continue
        if only_profit and state == "open":
            try:
                px = broker_price(prov, sym, "sell" if side == "buy" else "buy")
                if not fill or (px - fill) * (1 if side == "buy" else -1) <= 0: continue
            except Exception as e:
                log("flatten quote error", sym, str(e)[:100]); continue
        kind, x = ("orders", oid) if state == "pending" else ("deals", deal)
        st = call("DELETE", "/api/v1/accounts/%s/%s/%s" % (ACCS[prov], kind, x))[0]
        if st == 200:
            upd(db, sid, err="закрыто перед ролловером")
            note_card(db, sid, "rollover", "снял заявку перед ролловером" if state == "pending" else "закрыл сделку перед ролловером")
        log("rollover close", prov, sym, kind, st)


def broker_closed():
    """Weekend/holiday by the fx schedule: do not call the broker at all."""
    import sys
    if "/opt/trading-bot/fx" not in sys.path: sys.path.append("/opt/trading-bot/fx")
    import fx_sched
    return fx_sched.closed_by_schedule()


def fx_closed():
    n = time.gmtime(); now = time.time()
    return (n.tm_wday == 5 or (n.tm_wday == 4 and n.tm_hour >= 21) or (n.tm_wday == 6 and n.tm_hour < 21)
            or any(a - 5400 <= now < b for a, b in cal()))


def lock():
    """The watcher is a separate process: changes of orders and trades are made by one side at a time. close() releases."""
    f = open(S.DB + ".lock", "a"); fcntl.flock(f, fcntl.LOCK_EX)
    return f


def locked(fn):
    def run(*a, **k):
        with lock(): return fn(*a, **k)
    return run


@locked
def place(db, sid, prov, market, sym, s, price):
    now = int(time.time()); side, typ = s["side"], s["order_type"]
    entry = price if typ == "market" else float(s["entry"])
    expire = now + int(min(max(float(s.get("ttl_hours") or 8), 1), 24) * 3600)
    state, oid, err = "pending", None, None
    if market == "forex":
        acc = ACCS[prov]; tk = S.tick(sym)
        sl, tp = F.rnd(float(s["stop"]), tk), F.rnd(float(s["take"]), tk)
        form = {"ticker": sym, "side": side, "type": typ, "volume": S.VOL.get(sym, 1000), "stop_loss": sl, "take_profit": tp}
        if typ != "market":
            entry = F.rnd(entry, tk); form.update(price=entry, expiration=expire)
        st, r = call("POST", "/api/v1/accounts/%s/orders" % acc, form)
        oid = (r.get("data") or {}).get("order_id") if isinstance(r, dict) else None
        if not oid: state, err = "failed", "%s %s" % (st, str(r)[:150])
    db.execute("insert into trades(sid,prov,market,sym,side,typ,state,order_id,price,stop,take,t,expire) values(?,?,?,?,?,?,?,?,?,?,?,?,?)",
               (sid, prov, market, sym, side, typ, state, oid, entry, float(s["stop"]), float(s["take"]), now, expire))
    db.execute("update trades set err=? where sid=?", (err, sid)); db.commit()
    log("order", prov, market, sym, side, typ, entry, state, err or "")


def legs(sym, side):
    """What a trade buys and sells: buy EURUSD = long EUR, short USD. An index is not a currency."""
    if len(sym) != 6 or not sym.isalpha(): return set()
    d = 1 if side == "buy" else -1
    return {(sym[:3], d), (sym[3:], -d)}


def over_budget(db, prov, sym, side, risk, price_of):
    """Why a new forex trade does not fit the account's risk budget, or None."""
    if time.time() < S.T100: return None
    total, n, held = 0.0, 0, []
    for s, sd, fill, price, stop in db.execute("select sym,side,fill,price,stop from trades where prov=? and market='forex' and state in('pending','open')", (prov,)):
        n += 1; entry = fill or price; held.extend(legs(s, sd))
        if (entry - stop) * (1 if sd == "buy" else -1) > 0:      # a stop moved to break-even risks nothing
            total += S.risk_usd("forex", s, entry, stop, price_of)
    if n >= S.MAX_OPEN: return "уже открыто %d сделок из %d" % (n, S.MAX_OPEN)
    for cur, d in sorted(legs(sym, side)):
        if held.count((cur, d)) >= S.MAX_SAME:
            return "уже %d сделки на %s %s" % (S.MAX_SAME, "покупку" if d > 0 else "продажу", cur)
    row = db.execute("select balance from acc where prov=?", (prov,)).fetchone()
    limit = S.MAX_TOTAL * ((row and row[0]) or S.START["forex"])
    if total + risk > limit: return "суммарный риск %.2f USD выше лимита %.2f" % (total + risk, limit)
    return None


def upd(db, sid, **kw):
    db.execute("update trades set %s where sid=?" % ",".join(k + "=?" for k in kw), list(kw.values()) + [sid]); db.commit()


def protect(db, sid, acc, deal):
    sym, sl, tp = db.execute("select sym,stop,take from trades where sid=?", (sid,)).fetchone()
    tk = S.tick(sym)
    st, r = call("PUT", "/api/v1/accounts/%s/deals/%s" % (acc, deal), {"stop_loss": F.rnd(sl, tk), "take_profit": F.rnd(tp, tk)})
    ok = st == 200 and isinstance(r, dict) and r.get("code") == "ok"
    log("protect", sym, deal, st, str(r)[:150])
    if not ok:
        st2, r2 = call("DELETE", "/api/v1/accounts/%s/deals/%s" % (acc, deal))
        upd(db, sid, err="stop not set (%s), close: %s" % (str(r)[:80], st2))


def sync_broker(db):
    if broker_closed(): return    # WK1226b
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
                cand = [x for x in deals.values() if x.get("ticker") == sym and x.get("side") in (side, None) and x["id"] not in used
                        and (x.get("open_time") or 0) >= t - 60]    # not an older deal from history
                if cand:
                    x = cand[-1]; used.add(x["id"]); upd(db, sid, state="open", deal_id=x["id"], fill=x.get("open_price"), t_in=now); protect(db, sid, acc, x["id"])
                elif now - t > 120: upd(db, sid, state="canceled", t_out=now)
            elif did in deals and deals[did].get("status") == "closed":
                x = deals[did]; upd(db, sid, state="closed", exit=x.get("close_price"), pnl=x.get("profit"), t_out=now)


def stop_moved(db, sid, old):
    """Paper crypto: remember the stop in force before a move, so that earlier candles are not checked against the new one."""
    seen = db.execute("select seen from trades where sid=?", (sid,)).fetchone()[0] or 0
    if meta(db, "moved:%s" % sid) <= seen: meta(db, "old:%s" % sid, old)
    meta(db, "moved:%s" % sid, int(time.time()))


def sync_paper(db):
    """Crypto paper trades on Binance 1m candles. Stop is checked before take. Fee 0.1% per side."""
    for sid, sym, side, typ, state, price, stop, take, t, expire, fill, seen in db.execute(
            "select sid,sym,side,typ,state,price,stop,take,t,expire,fill,seen from trades where market='crypto' and state in('pending','open')").fetchall():
        k = 1 if side == "buy" else -1
        if db.execute("select state from trades where sid=?", (sid,)).fetchone()[0] not in ("pending", "open"): continue
        if state == "pending" and typ == "market":
            upd(db, sid, state="open", fill=price, t_in=t, seen=t); continue
        rows = S.http("https://api.binance.com/api/v3/klines?symbol=%sUSDT&interval=1m&startTime=%d&limit=1000" % (sym, ((seen or t) // 60 + 1) * 60000))
        for row in rows:
            ts = row[0] // 1000
            if ts + 60 > time.time(): break
            hi, lo = float(row[2]), float(row[3]); seen = ts
            if state == "pending":
                if ts > expire or not fx_closed():
                    state = "canceled"; upd(db, sid, state=state, t_out=ts, err=None if ts > expire else "снята: открылся форекс"); break
                below = (typ == "limit") == (k == 1)
                if not (lo <= price if below else hi >= price): continue
                state, fill = "open", price; upd(db, sid, state=state, fill=fill, t_in=ts)
                # Haiku places several orders on a pair: the first fill cancels the rest
                db.execute("update trades set state='canceled', t_out=?, err='снята: сработала другая заявка по паре' where sym=? and prov='haiku' "
                           "and state='pending' and sid!=? and (select prov from trades where sid=?)='haiku'", (ts, sym, sid, sid)); db.commit()
            sl = meta(db, "old:%s" % sid) if ts <= meta(db, "moved:%s" % sid) else stop
            out = sl if (lo <= sl if k == 1 else hi >= sl) else take if (hi >= take if k == 1 else lo <= take) else None
            if out:
                qty = 5.5 / fill
                upd(db, sid, state="closed", exit=out, t_out=ts, pnl=round(qty * k * (out - fill) - 0.001 * qty * (out + fill), 4)); break
        upd(db, sid, seen=seen)


@locked
def sync(db):
    if not broker_closed():
        try: flatten(db)
        except Exception as e: log("flatten error", str(e)[:200])
    for f in (sync_broker, sync_paper):
        try: f(db)
        except Exception as e: log("sync error", f.__name__, str(e)[:200])


BATCH = {}            # sym -> ready Gemini answer
class Cur(threading.local): sym = None
CUR = Cur()           # symbol being processed inside a cycle, own for every queue
CHUNK = 5


def ask(prov, keys, text):
    if is_gem(prov) and CUR.sym:
        got = BATCH.pop((prov, CUR.sym), None)
        if isinstance(got, tuple): return got
        raise RuntimeError(got or "no answer for this symbol in the batch")
    return ask_one(prov, keys, text)


def skipped(db, prov, sym):
    """A symbol rests only when every participant asked to come back later, so that all of them see the same situations.
    After cancelling its own order a model still rests on that symbol alone ("cool")."""
    def later(key):
        r = db.execute("select v from meta where k=?", (key,)).fetchone()
        return bool(r) and time.time() < float(r[0])
    market = "forex" if sym == "US500" or len(sym) == 6 else "crypto"
    return later("cool:%s:%s" % (prov, sym)) or all(later("skip:%s:%s" % (p, sym)) for p in provs(market) if watches(p, sym))


def set_skip(db, prov, sym, s):
    try: h = min(max(float(s.get("recheck_hours") or 4), 4), 48)
    except (TypeError, ValueError): h = 4
    until = time.time() + h * 3600 - 1800         # half an hour early so the matching 4h cycle takes it
    db.execute("insert or replace into meta values(?,?)", ("skip:%s:%s" % (prov, sym), str(until))); db.commit()
    return "вернётся к паре через %g ч" % h if h > 4 else ""


def memo(db, prov, market, sym):
    """Gemini only: what it decided on this symbol in the last 24 h, and the cancel condition of its open trade."""
    told = bot_note(db, prov, sym)
    if not is_gem(prov): return told
    now = time.time(); since = now - 86400; ev = []
    ago = lambda x: "%.0f h ago" % ((now - x) / 3600)
    for sid, side, typ, entry, stop, take, t0, state, t_out, pnl, err, why, cancel in db.execute(
            """select t.sid,t.side,t.typ,t.price,t.stop,t.take,t.t,t.state,t.t_out,t.pnl,t.err,s.reason,s.cancel_if
               from trades t join signals s on s.id=t.sid where t.prov=? and t.market=? and t.sym=?
               and (t.t>=? or t.t_out>=? or t.state in('open','pending'))""", (prov, market, sym, since, since)).fetchall():
        if t0 >= since: ev.append((t0, "placed %s %s entry %s stop %s take %s. %s" % (side, typ, entry, stop, take, str(why)[:250])))
        by_model = False
        for mt, result, price, note in db.execute("select t,result,price,note from manage where sid=? and result in('closed','canceled') and t>=?", (sid, since)):
            by_model = True
            ev.append((mt, "you %s the %s at price %s. %s" % ("closed" if result == "closed" else "cancelled", side, price, str(note)[:250])))
        if not by_model and t_out and t_out >= since:
            if state == "closed": ev.append((t_out, "the %s was closed by stop or take, result %+.2f USD" % (side, pnl or 0)))
            elif state == "canceled": ev.append((t_out, "the bot cancelled your %s order by your price levels or because the take was reached without a fill" % side if str(err).startswith("бот снял") else "the %s order expired unfilled" % side))
        if state == "open" and cancel: ev.append((now, "cancel condition you named for the open trade: %s" % cancel))
    if not ev: return told
    return told + "\nYour own earlier decisions on %s (for information):\n%s" % (sym, "\n".join(
        "- %s: %s" % ("now" if x >= now else ago(x), y) for x, y in sorted(ev)))


def ask_batch(db, keys, market, prov, syms):
    """One Gemini request for several symbols (free tier: 20 requests a day per model)."""
    parts, want = [], []
    for sym in syms:
        q = "select count(*) from trades where prov=? and market=? and state in('pending','open')"
        held = db.execute("select t.side,t.fill,t.stop,t.take,s.reason from trades t join signals s on s.id=t.sid where t.prov=? and t.market=? and t.sym=? and t.state='open'", (prov, market, sym)).fetchone()
        busy = db.execute(q + " and sym=?", (prov, market, sym)).fetchone()[0]
        if not held and (busy or sym not in (S.FX if market == "forex" else S.CRYPTO) or db.execute(q, (prov, market)).fetchone()[0] >= MAXN or skipped(db, prov, sym)): continue
        try:
            text = S.snapshot(market, sym)[0]
        except Exception as e:
            BATCH[(prov, sym)] = "data error %s" % e; continue
        if held:
            text += S.related(sym)
            text += "\nOPEN TRADE to manage: %s filled at %s, stop %s, take %s. Idea: %s" % held
        parts.append("=== %s ===\n%s" % (sym, text + memo(db, prov, market, sym))); want.append(sym)
    if not want: return
    ver, _, rules = lessons(db, book(prov, market))
    keep = S.sysprompt()
    try:
        S.CTX.system = (keep + "\n\nYou get several symbols at once. Judge each one separately. For a symbol with an OPEN TRADE decide instead: "
                    "action hold|update|close with stop, take, reason (the stop may only move in the direction of profit). " + STOP_RULES + " "
                    "Reply with ONE JSON object {\"results\":[{\"symbol\":\"...\", ...fields...}]} with one item per symbol.")
        sent = "\n\n".join(parts) + "\n" + rules_text(db, prov, market)
        model, raw, ti, to = ask_one(prov, keys, sent)
        if ver: model += "/v%d" % ver
        for item in json.loads(re.search(r"\{.*\}", raw, re.S).group(0))["results"]:
            sym = item.pop("symbol", None)
            if sym in want:
                BATCH[(prov, sym)] = (model, json.dumps(item, ensure_ascii=False), (ti or 0) // len(want), (to or 0) // len(want))
        log("batch", prov, " ".join(want), model, ti, to)
    except Exception as e:
        for sym in want: BATCH[(prov, sym)] = "batch: " + str(e)[:500]
        log("batch error", str(e)[:300])
    finally:
        S.CTX.system = keep


# One queue for every participant: its requests go one after another, different participants do not wait for each other.
QUEUES, BUSY = {}, set()


def worker(q):
    db = init()
    while True:
        fn, done, key = q.get()
        try: fn(db)
        except Exception as e: log("queue error", str(e)[:200])
        finally:
            CUR.sym = S.CTX.system = S.CTX.timeout = None
            try: db.commit()
            except Exception: pass
            BUSY.discard(key); done.set()


def submit(prov, fn, key=None):
    """Put a job into the participant's queue. None: a job with this key is already waiting or running."""
    if key:
        if key in BUSY: return None
        BUSY.add(key)
    if prov not in QUEUES:
        QUEUES[prov] = queue.Queue()
        threading.Thread(target=worker, args=(QUEUES[prov],), daemon=True).start()
    done = threading.Event()
    QUEUES[prov].put((fn, done, key))
    return done


def in_queues(jobs):
    """Run {participant: job} side by side and wait for all of them."""
    for done in [submit(p, fn) for p, fn in jobs.items()]: done.wait()


BLOCKED = {}          # model -> time of the next daily quota reset


def quota_reset(now=None):
    """Google resets daily quotas at midnight Pacific time."""
    d = datetime.datetime.fromtimestamp(now or time.time(), ZoneInfo("America/Los_Angeles"))
    return datetime.datetime.combine(d.date() + datetime.timedelta(days=1), datetime.time(), d.tzinfo).timestamp()


def ask_one(prov, keys, text):
    if prov == HK.PROV: return (HK.MODEL,) + HK.ask(text, S.sysprompt())
    models = CHAIN[prov] if is_gem(prov) else [GROQ[prov]]
    models = [m for m in models if time.time() >= BLOCKED.get(m, 0)]
    if not models: raise RuntimeError("daily quota is used up on all models")
    errs = []
    for i, m in enumerate(models):
        try:
            return (m,) + S.ask(prov, m, keys["GEMINI_API_KEY" if is_gem(prov) else "GROQ_API_KEY"], text)
        except Exception as e:
            body = e.read().decode("utf-8", "replace") if hasattr(e, "read") else ""
            q = re.findall(r'"quotaId": *"([^"]+)"|"message": *"([^"]{0,90})', body)
            errs.append("%s: %s %s" % (m, str(e)[:40], " ".join(x or y for x, y in q[:3])))
            log("model error", errs[-1])
            if is_gem(prov) and getattr(e, "code", None) == 429 and re.search(r'"quotaId": *"[^"]*PerDay', body):
                BLOCKED[m] = quota_reset(); log("model skipped until quota reset", m)
            if i == len(models) - 1: raise RuntimeError(" | ".join(errs))
            time.sleep(3)


def broker_price(prov, sym, side):
    """Price the broker would fill now: ask for buy, bid for sell."""
    st, r = call("GET", "/api/v1/accounts/%s/instruments/%s/quote" % (ACCS[prov], sym))
    q = (r.get("data") if isinstance(r, dict) else None) or {}
    v = q.get("ask_price" if side == "buy" else "bid_price")
    if st != 200 or not v: raise RuntimeError("no broker quote")
    return float(v)


REVIEW = """You review your own closed trades to trade better. Wins and losses are both given. One stop can be pure chance:
keep only conclusions supported by several trades. Do not discuss position size. Reply with ONE JSON object:
{"lessons":["short rule", ...]} with at most 5 rules, revising your previous ones.
Write every rule in Russian, as a complete sentence of at most 300 characters. The key "lessons" stays in English."""


def book(prov, market, orders=False):
    """Lessons are kept per model and per market: forex and crypto conclusions never mix."""
    return "%s@%s%s" % (prov, market, ":orders" if orders else "")


def lessons(db, prov):
    return db.execute("select ver, upto, text from lessons where prov=? order by ver desc limit 1", (prov,)).fetchone() or (0, 0, "")


ORDER_REVIEW = """You review your own orders that were never filled, to place entries better. For each you get your order and what the price
did afterwards. Keep only conclusions supported by several orders: entry placement, order type, lifetime, when not to place an order.
A missed move is not automatically a mistake: check whether filling would have ended in the take or the stop. Reply with ONE JSON object:
{"lessons":["short rule", ...]} with at most 5 rules, revising your previous ones.
Write every rule in Russian, as a complete sentence of at most 300 characters. The key "lessons" stays in English."""

AFTER = 86400          # an unfilled order is judged a day after it was removed


NO_RULES = {"groq"}      # GPT works without its own rules since 02.01: they narrowed its entries; the texts stay in the journal


def rules_text(db, prov, market):
    if prov in NO_RULES: return ""
    out = ""
    for key, title in ((book(prov, market), "past trades"), (book(prov, market, True), "unfilled orders")):
        ver, _, rules = lessons(db, key)
        if ver: out += "\nYour own rules from your %s:\n%s" % (title, rules)
    return out


def order_story(db, sid):
    market, sym, side, typ, entry, stop, take, t, t_out, err, price, why, how = db.execute(
        """select t.market,t.sym,t.side,t.typ,t.price,t.stop,t.take,t.t,t.t_out,t.err,s.price,s.reason,s.approach
           from trades t join signals s on s.id=t.sid where t.sid=?""", (sid,)).fetchone()
    if market == "crypto":
        rows = S.http("https://api.binance.com/api/v3/klines?symbol=%sUSDT&interval=1h&startTime=%d&limit=72" % (sym, t * 1000))
    else:
        rows = S.kl(sym, "1h", 500)
    rows = [(int(r[0]) / 1000, float(r[2]), float(r[3])) for r in rows]
    rows = [r for r in rows if t <= r[0] <= t_out + AFTER]
    if not rows: raise RuntimeError("no candles for %s" % sym)
    k = 1 if side == "buy" else -1
    below = (typ == "limit") == (k == 1)
    life = [r for r in rows if r[0] <= t_out] or rows[:1]
    near = min(r[2] for r in life) if below else max(r[1] for r in life)
    miss = max((near - entry) if below else (entry - near), 0) / entry * 100
    filled, end, gone = None, None, False
    for ts, hi, lo in rows:
        if filled is None:
            if (lo <= entry) if below else (hi >= entry): filled = ts
            elif (hi >= take) if k == 1 else (lo <= take): gone = True
        if filled is not None:
            if (lo <= stop) if k == 1 else (hi >= stop): end = "stop"
            elif (hi >= take) if k == 1 else (lo <= take): end = "take"
            if end: break
    after = ("price reached the entry %.0f h after removal" % max((filled - t_out) / 3600, 0) if filled else "price did not reach the entry")
    if filled: after += ", then " + ("hit the %s" % end if end else "hit neither stop nor take")
    if gone: after += "; before that price went to the take level without you"
    return ("%s %s %s %s entry %s stop %s take %s, price when placed %s, removed after %.0f h (%s)\nYour approach: %s. %s\n"
            "Closest to entry while waiting: %.2f%% short. Afterwards: %s.") % (
        market, sym, side, typ, entry, stop, take, price, (t_out - t) / 3600, "cancelled by the bot (price levels or take reached without a fill)" if str(err).startswith("бот снял") else "cancelled by you" if err else "expired", how, why, miss, after)


def review_unfilled(db, keys, size=10):
    for market, prov in [(m, p) for m in ("forex", "crypto") for p in provs(m)]:
        if prov in NO_RULES: continue
        key = book(prov, market, True)
        ver, upto, old = lessons(db, key)
        ids = [r[0] for r in db.execute("""select sid from trades where prov=? and market=? and state='canceled' and typ!='market' and fill is null
            and t_out is not null and t_out<=? and (err='модель сняла заявку' or err like 'бот снял%' or (err is null and t_out>=expire-60))
            order by t_out, sid""", (prov, market, int(time.time()) - AFTER))]
        if len(ids) < upto + size: continue
        keep = S.sysprompt()
        try:
            text = "Previous rules:\n%s\n\n%s" % (old or "none", "\n\n".join(order_story(db, x) for x in ids[upto:upto + size]))
            S.CTX.system = ORDER_REVIEW
            model, raw = ask_one(prov, keys, text)[:2]
            rules = [str(x)[:600] for x in json.loads(re.search(r"\{.*\}", raw, re.S).group(0))["lessons"]][:5]
            db.execute("insert into lessons values(?,?,?,?,?,?)", (key, ver + 1, upto + size, int(time.time()), model, "\n".join("- " + x for x in rules)))
            db.commit(); log("order lessons", prov, "v%d" % (ver + 1), rules)
        except Exception as e:
            log("order lessons error", prov, str(e)[:200])
        finally:
            S.CTX.system = keep


def after_candles(market, sym, t0, t1):
    if market == "crypto":
        rows = S.http("https://api.binance.com/api/v3/klines?symbol=%sUSDT&interval=1h&limit=300" % sym)
    else:
        rows = S.kl(sym, "1h", 300)
    cut = [r for r in rows if t0 - 3600 <= int(r[0]) / 1000 <= t1 + 3 * 3600][:24]
    return " ".join("%.6g/%.6g/%.6g" % (float(r[2]), float(r[3]), float(r[4])) for r in cut)


def trade_story(db, sid):
    market, sym, side, typ, price, stop, take, fill, ex, pnl, t_in, t_out, snap, why, how = db.execute(
        """select t.market,t.sym,t.side,t.typ,t.price,t.stop,t.take,t.fill,t.exit,t.pnl,t.t_in,t.t_out,s.snapshot,s.reason,s.approach
           from trades t join signals s on s.id=t.sid where t.sid=?""", (sid,)).fetchone()
    part = [x for x in snap.split("4h closed candles")[-1].split("1h closed candles")[0].split("\n")[1:]
            if x[:1].isdigit() and "indicators" not in x]
    return ("%s %s %s %s entry %s filled %s stop %s take %s exit %s result %+.2f USD\nYour approach: %s. %s\n"
            "4h closes before: %s\n1h after entry (high/low/close): %s") % (
        market, sym, side, typ, price, fill, stop, take, ex, pnl or 0, how, why,
        " ".join(x.split()[5] for x in part[-12:]), after_candles(market, sym, t_in or t_out, t_out))


def review(db, keys):
    for market, prov in [(m, p) for m in ("forex", "crypto") for p in provs(m)]:
        if prov in NO_RULES: continue
        key = book(prov, market)
        ver, upto, old = lessons(db, key)
        closed = [r[0] for r in db.execute("select sid from trades where prov=? and market=? and state='closed' order by t_out, sid", (prov, market))]
        if len(closed) < upto + 10: continue
        keep = S.sysprompt()
        try:
            text = "Previous rules:\n%s\n\n%s" % (old or "none", "\n\n".join(trade_story(db, x) for x in closed[upto:upto + 10]))
            S.CTX.system = REVIEW
            model, raw, ti, to = ask(prov, keys, text)
            rules = [str(x)[:600] for x in json.loads(re.search(r"\{.*\}", raw, re.S).group(0))["lessons"]][:5]
            db.execute("insert into lessons values(?,?,?,?,?,?)", (key, ver + 1, upto + 10, int(time.time()), model, "\n".join("- " + x for x in rules)))
            db.commit(); log("lessons", key, "v%d" % (ver + 1), rules)
        except Exception as e:
            log("review error", prov, str(e)[:200])
        finally:
            S.CTX.system = keep


STOP_RULES = "For a buy the stop is below the current price and protection means moving it UP; for a sell the stop is above the price and protection means moving it DOWN. A stop cannot be placed on the other side of the current price, so break-even is possible only when the trade is in profit. Keep the stop at least 10 pips (US500 index: 0.1%, crypto: 0.2%) from the price. Partial closing is not available."
MANAGE = """You manage your own open trade with full freedom of method. Decide: hold, move stop and/or take, or close now.
The bot only allows the stop to move in the direction of profit. Reply with ONE JSON object only:
{"action":"hold"|"update"|"close","stop":number,"take":number,"reason":"1-2 sentences in Russian"}"""
MANAGE += "\n" + STOP_RULES
MANAGE += " While the trade is in profit, a moved stop must be beyond the entry on the profit side (by at least 2 pips; US500: 0.02%, crypto: 0.25%). If there is no room for that, leave the stop where it is."


def be_buffer(market, sym, fill):
    """How far beyond the entry a stop must be to count as break-even."""
    if market != "forex": return fill * 0.0025
    return fill * 0.0002 if sym == "US500" else 0.02 if sym.endswith("JPY") else 0.0002


def note_card(db, sid, result, note, price=None, model="bot"):
    """A line in the trade card about what the bot did."""
    stop, take = db.execute("select stop,take from trades where sid=?", (sid,)).fetchone()
    db.execute("insert into manage values(?,?,?,?,?,?,?,?)", (int(time.time()), sid, model, result, stop, take, price, note))
    db.commit()


def manage(db, prov, market, sym, text, price, keys):
    row = db.execute("""select t.sid,t.side,t.fill,t.stop,t.take,t.deal_id,s.approach,s.reason from trades t join signals s on s.id=t.sid
        where t.prov=? and t.market=? and t.sym=? and t.state='open'""", (prov, market, sym)).fetchone()
    if not row: return
    sid, side, fill, stop, take, deal, how, why = row
    k = 1 if side == "buy" else -1
    text += S.related(sym)
    keep, held = S.sysprompt(), None
    try:
        S.CTX.system = MANAGE
        tail = "\nYour open trade: %s filled at %s, stop %s, take %s. Your idea was: %s. %s" % (side, fill, stop, take, how, why)
        try:
            model, raw = ask(prov, keys, text + memo(db, prov, market, sym) + tail)[:2]
        except Exception as e:
            if prov not in GROQ or "429" not in str(e): raise
            with S.SNAP:
                full, extra = dict(S.BARS), S.EXTRA
                try:
                    S.EXTRA = False; S.BARS.update({"1d": 8, "4h": 12, "1h": 16}); short = S.snapshot(market, sym)[0] + S.related(sym)
                finally:
                    S.BARS.update(full); S.EXTRA = extra
            time.sleep(30); model, raw = ask(prov, keys, short + tail)[:2]
        s = json.loads(re.search(r"\{.*\}", raw, re.S).group(0))
        held = lock()
        stop, take, state = db.execute("select stop,take,state from trades where sid=?", (sid,)).fetchone()     # the bot may have moved the stop meanwhile
        if state != "open":
            note_card(db, sid, "filled", "ответ пришел, когда сделка уже закрыта: " + str(s.get("reason", ""))[:300], price, model)
            return True
        act, note, new_sl, new_tp = s.get("action"), str(s.get("reason", ""))[:400], stop, take
        px = broker_price(prov, sym, "sell" if k == 1 else "buy") if market == "forex" else quote(prov, market, sym, side)     # the model may have thought for minutes
        result = "hold"
        if act == "close":
            if market == "forex":
                st = call("DELETE", "/api/v1/accounts/%s/deals/%s" % (ACCS[prov], deal))[0]; result = "closed" if st == 200 else "close failed %s" % st
            else:
                q = 5.5 / fill; result = "closed"
                upd(db, sid, state="closed", exit=px, t_out=int(time.time()), pnl=round(q * k * (px - fill) - 0.001 * q * (px + fill), 4))
        elif act == "update":
            gap = S.min_gap(sym, px) if market == "forex" else px * 0.002
            no = []
            v = float(s.get("stop") or stop)
            if abs(v - stop) > stop * 1e-6:
                back = k * (v - stop) < 0 and bot_moved(db, sid)
                if back:
                    floor = back_floor(prov, market, sym, fill); edge = fill + k * floor
                    if market == "forex": edge = float(F.rnd(edge, S.tick(sym)))
                    back = k * (stop - edge) > 0
                if back:                                         # the model may undo the bot's move, down to break-even
                    if k * (v - edge) < 0: note += " [Бот: ближе %.6g к входу нельзя, стоп поставлен на %.6g вместо %.6g]" % (floor, edge, v); v = edge
                    if k * (px - v) < gap: no.append("стоп %s: слишком близко к цене %.6g" % (v, px))
                    else: new_sl = v
                elif k * (v - stop) < 0: no.append("стоп %s: это дальше от цены, чем сейчас, увеличивать риск нельзя" % v)
                elif k * (px - v) <= 0: no.append("стоп %s: цена %.6g уже за этим уровнем, стоп сработал бы сразу" % (v, px))
                elif k * (px - v) < gap: no.append("стоп %s: слишком близко к цене %.6g" % (v, px))
                elif k * (px - fill) > 0 and k * (v - fill) < be_buffer(market, sym, fill) * 0.999: no.append("стоп %s: сделка в плюсе, переносим только выше входа с запасом (для продажи ниже)" % v)
                else: new_sl = v
            v = float(s.get("take") or take)
            if abs(v - take) > take * 1e-6:
                if k * (v - px) < gap: no.append("цель %s: слишком близко к цене %.6g или уже пройдена" % (v, px))
                else: new_tp = v
            if no: note = note + " [Бот отклонил: " + "; ".join(no) + "]"
            if (new_sl, new_tp) == (stop, take): result = "отклонено" if no else "hold"
            else:
                ok = True
                if market == "forex":
                    tk = S.tick(sym)
                    st, r = call("PUT", "/api/v1/accounts/%s/deals/%s" % (ACCS[prov], deal), {"stop_loss": F.rnd(new_sl, tk), "take_profit": F.rnd(new_tp, tk)})
                    ok = st == 200 and isinstance(r, dict) and r.get("code") == "ok"
                if ok:
                    if market == "crypto": stop_moved(db, sid, stop)
                    upd(db, sid, stop=new_sl, take=new_tp); result = "updated"
                    if k * (new_sl - stop) < 0: meta(db, "wide:%s" % sid, meta(db, "peak:%s" % sid))
                else: result = "broker refused"
        db.execute("insert into manage values(?,?,?,?,?,?,?,?)", (int(time.time()), sid, model, result, new_sl, new_tp, px, note))
        meta(db, "auto:%s" % sid, 0)
        db.commit(); log("manage", prov, sym, result, new_sl, new_tp)
        return True
    except Exception as e:
        if held: held.close(); held = None          # take_over locks again
        log("manage error", prov, sym, str(e)[:200])
        code = re.search(r"HTTP(?: Error)? (\d{3})", str(e))
        note_card(db, sid, "no answer", "%s: %s" % (prov, "ошибка " + code.group(1) if code else "нет ответа или ответ не разобран"), price)
        take_over(db, prov, market, sym, sid, side, fill)
    finally:
        S.CTX.system = keep
        if held: held.close()


# Between the 4h and 1h reviews the bot watches open trades itself and calls the model on an event.
# R = distance from the entry to the first stop. Events: profit reached R/2; then a third of the peak profit given back.
EV_START, EV_BACK, EV_PAUSE, LOCK = 0.5, 1 / 3, 600, 0.5
EV_MIN, EV_MAX = 0.30, 1.00          # USD bounds of the first level
EV_CRYPTO = 0.006                    # crypto: the first level is at least this share of the price
_WATCHED = [0.0]


def meta(db, key, value=None):
    if value is None:
        r = db.execute("select v from meta where k=?", (key,)).fetchone()
        return float(r[0]) if r else 0.0
    db.execute("insert or replace into meta values(?,?)", (key, str(value))); db.commit()


BACK_FLOOR = 0.004      # a stop moved back by the model never goes closer to the entry than this (on the profit side)


def spread(prov, sym):
    """The usual spread: median over the last recorded day. Not recorded (US500): the broker's quote now."""
    try:
        c = sqlite3.connect("file:%s?mode=ro" % S.QDB, uri=True, timeout=2)
        r = sorted(x[0] for x in c.execute("select sp/n from bars where sym=? and n>0 order by t desc limit 1440", (sym,))); c.close()
        if r: return r[len(r) // 2]
    except Exception:
        pass
    return broker_price(prov, sym, "buy") - broker_price(prov, sym, "sell")


def back_floor(prov, market, sym, fill):
    """How close to the entry (on the profit side) a model may move back a stop that the bot has tightened.
    Forex: three times the costs, and the only cost there is the spread."""
    if market != "forex": return fill * BACK_FLOOR
    try: return 3 * spread(prov, sym)
    except Exception as e:
        log("spread error", sym, str(e)[:100]); return 3 * be_buffer(market, sym, fill)


def bot_moved(db, sid):
    """Did the bot move the stop after the last answer of a model?"""
    last = db.execute("select max(t) from manage where sid=? and model!='bot'", (sid,)).fetchone()[0] or 0
    return db.execute("select count(*) from manage where sid=? and model='bot' and result='updated' and t>?", (sid, last)).fetchone()[0] > 0


def take_over(db, prov, market, sym, sid, side, fill):
    """Any failed call, planned reviews included: the bot guards the stop until a model answers."""
    try:
        k = 1 if side == "buy" else -1
        meta(db, "auto:%s" % sid, 1)
        if market == "forex" and (fx_closed() or not sym_open(sym) or rollover(entry=True, sym=sym)): return
        px = quote(prov, market, sym, side)
        peak = max(k * (px - fill), meta(db, "peak:%s" % sid)); meta(db, "peak:%s" % sid, peak)
        guard(db, prov, market, sid, sym, k, fill, peak, px, fill * 1e-6)
    except Exception as e:
        log("take over error", prov, sym, str(e)[:200])


def kept(k, fill, stop, stop0):
    """Text for the card: what the stop holds now."""
    held = k * (stop - fill)
    if held <= 0: return "стоп %.6g, прибыль он пока не защищает" % stop
    risk = abs(fill - (stop0 or stop))
    return "стоп %.6g держит +%.2f%%%s" % (stop, held / fill * 100, " (%.2f R)" % (held / risk) if risk else "")


@locked
def guard(db, prov, market, sid, sym, k, fill, peak, px, step):
    """The model did not answer: the bot keeps LOCK of the peak profit with the stop. It only tightens, never closes."""
    stop, take, deal, stop0 = db.execute("select stop,take,deal_id,stop0 from trades where sid=? and state='open'", (sid,)).fetchone()
    gap = S.min_gap(sym, px) if market == "forex" else px * 0.002
    be = be_buffer(market, sym, fill)
    new = fill + k * max(be, LOCK * peak)
    if k * (px - new) < gap: new = px - k * gap             # the price is already close: as tight as allowed
    wide = meta(db, "wide:%s" % sid)                        # a model moved the stop back: wait for a clearly higher peak
    held_back = wide and peak < wide + 0.25 * abs(fill - (stop0 or stop))
    if held_back or k * (new - fill) < be * 0.999 or k * (new - stop) <= step:
        if step < fill * 1e-5: note_card(db, sid, "no room", "Модель не ответила, бот следит за сделкой: " + kept(k, fill, stop, stop0), px)
        return
    result = "updated"
    if market == "forex":
        tk = S.tick(sym); new = float(F.rnd(new, tk))
        st, r = call("PUT", "/api/v1/accounts/%s/deals/%s" % (ACCS[prov], deal), {"stop_loss": F.rnd(new, tk), "take_profit": F.rnd(take, tk)})
        if not (st == 200 and isinstance(r, dict) and r.get("code") == "ok"): result = "broker refused"
    if result == "updated":
        if market == "crypto": stop_moved(db, sid, stop)
        upd(db, sid, stop=new)
    db.execute("insert into manage values(?,?,?,?,?,?,?,?)", (int(time.time()), sid, "bot", result, new, take, px,
               "Модель не ответила, бот подтянул стоп: " + kept(k, fill, new, stop0)))
    db.commit(); log("guard", prov, sym, result, new)


def quote(prov, market, sym, side):
    """Price at which the trade would close now: from the quote recorder (seconds old), else asked from the broker at most every 10 s."""
    if market != "forex":
        got = _PX.get(sym)
        if not got or time.time() - got[0] > 1:
            got = _PX[sym] = (time.time(), float(S.http("https://api.binance.com/api/v3/ticker/price?symbol=%sUSDT" % sym)["price"]))
        return got[1]
    try:
        c = sqlite3.connect("file:%s?mode=ro" % S.QDB, uri=True, timeout=2)
        t, bid, ask_ = c.execute("select t,bid,ask from last where sym=?", (sym,)).fetchone(); c.close()
        if time.time() - t < 30: return bid if side == "buy" else ask_
    except Exception:
        pass
    got = _PX.get((sym, side))
    if not got or time.time() - got[0] > 10:
        got = _PX[(sym, side)] = (time.time(), broker_price(prov, sym, "sell" if side == "buy" else "buy"))
    return got[1]


_PX = {}


def fast_step(db):
    """Every second: remember the peak profit and, while the model is silent, trail the stop.
    Runs in its own thread, so a slow model answer or a 4h cycle does not stop it."""
    for sid, prov, market, sym, side, fill, stop, stop0 in db.execute(
            "select sid,prov,market,sym,side,fill,stop,stop0 from trades where state='open' and fill is not null").fetchall():
        try:
            if market == "forex" and (fx_closed() or not sym_open(sym) or rollover(entry=True, sym=sym)): continue
            k = 1 if side == "buy" else -1
            risk = abs(fill - (stop0 or stop))
            if not risk: continue
            px = quote(prov, market, sym, side)
            profit = k * (px - fill)
            peak = meta(db, "peak:%s" % sid)
            if profit > peak: peak = profit; meta(db, "peak:%s" % sid, peak)
            if meta(db, "auto:%s" % sid): guard(db, prov, market, sid, sym, k, fill, peak, px, 0.1 * risk)
        except Exception as e:
            log("fast watch error", prov, sym, str(e)[:200])


def fast_loop():
    db = sqlite3.connect(S.DB, timeout=30)
    while True:
        try: fast_step(db)
        except Exception as e: log("fast watch error", str(e)[:200])
        time.sleep(1)


def bot_note(db, prov, sym):
    """Tells the model what the bot did with the stop while the model did not answer."""
    row = db.execute("select sid,stop,stop0,market,side,fill from trades where prov=? and sym=? and state='open'", (prov, sym)).fetchone()
    if not row: return ""
    sid, stop, stop0, market, side, fill = row
    last = db.execute("select max(t) from manage where sid=? and model!='bot'", (sid,)).fetchone()[0] or 0
    n, t = db.execute("select count(*),max(t) from manage where sid=? and model='bot' and result='updated' and t>?", (sid, last)).fetchone()
    if not n: return ""
    note = ("\nNOTE: you did not answer when you were called, so the bot itself moved your stop to keep part of the profit "
            "(%d times, last at %s UTC). The stop is now %.6g, at first it was %.6g. You decide from here." % (n, time.strftime("%H:%M", time.gmtime(t)), stop, stop0 or stop))
    k = 1 if side == "buy" else -1
    floor = back_floor(prov, market, sym, fill)
    if k * (stop - fill) > floor:
        note += (" This once you may also move the stop back, further from the price, if your analysis calls for it (for example beyond a candle "
                 "low or high), but not past %.6g (the entry %s %.6g)." % (fill + k * floor, "plus" if k == 1 else "minus", floor))
    return note


def start_move(prov, market, sym, fill, risk):
    """Price move in profit that makes the first call. Forex: half of R, but not less than 0.30 and not more than 1 USD."""
    if market != "forex": return max(EV_START * risk, EV_CRYPTO * fill)     # not less than 3 fees
    money = S.risk_usd(market, sym, fill, fill - risk, lambda x: quote(prov, "forex", x, "buy"))
    return risk * min(EV_MAX, max(EV_MIN, EV_START * money)) / money


# A pending order is checked once more when the price comes near it: within NEAR of the distance entry-stop.
NEAR, FAR, AGAIN, YOUNG = 0.35, 0.75, 900, 300
QUICK, QUICK_WAIT = ["gemini-3.6-flash", "gemini-3.5-flash"], 30     # the answer is needed before the order fills

ENTRY_CHECK = """The price is now close to your own PENDING order and may fill it within minutes. Look at HOW the price is coming to the level
(5m and 1m candles): a calm retest or a strong impulse that is likely to run through the stop. Is your idea still valid?
The order cannot be changed: keep it or cancel it. Reply with ONE JSON object only:
{"action":"keep"|"cancel","reason":"1-2 sentences in Russian"}"""


def broker_bars(sym, tf, n):
    """5m/1m from the broker's own 1m recorder: Yahoo 1m forex candles are often flat."""
    step = {"1m": 60, "5m": 300}[tf]
    try:
        c = sqlite3.connect("file:%s?mode=ro" % S.QDB, uri=True, timeout=2)
        raw = c.execute("select t,o,h,l,c from bars where sym=? and t>=? order by t", (sym, int(time.time()) - step * (n + 2))).fetchall(); c.close()
    except Exception:
        return []
    B = {}
    for t, o, h, l, cl in raw:
        z = t // step * step
        if z + step > time.time(): continue
        b = B.get(z)
        B[z] = [b[0], b[1], max(b[2], h), min(b[3], l), cl] if b else [z * 1000, o, h, l, cl]
    return [B[z] for z in sorted(B)][-n:]


def bars_text(market, sym, tf, n):
    rows = broker_bars(sym, tf, n) if market == "forex" else []
    if len(rows) < n // 2: rows = S.candles(market, sym, tf, n)
    return "\n%s candles, the latest closed ones, oldest first (UTC hour:minute, open high low close):\n%s" % (
        tf, "\n".join("%s %s" % (time.strftime("%H:%M", time.gmtime(r[0] / 1000)), " ".join("%.6g" % x for x in r[1:5])) for r in rows))


def touched(market, sym, side, typ, entry, since):
    """Paper crypto: did the price reach the order while the model was thinking? Includes the unfinished minute."""
    if market != "crypto": return False
    rows = S.http("https://api.binance.com/api/v3/klines?symbol=%sUSDT&interval=1m&startTime=%d&limit=10" % (sym, int(since // 60 * 60000)))
    down = (side == "buy") == (typ == "limit")          # the price has to fall to reach the order
    return any(float(r[3]) <= entry if down else float(r[2]) >= entry for r in rows)


def check_entry(db, row, px, keys):
    sid, prov, market, sym, side, typ, entry, stop, take, oid, expire, placed = row
    if db.execute("select state from trades where sid=?", (sid,)).fetchone()[0] != "pending": return
    why = db.execute("select approach,reason,cancel_if from signals where id=?", (sid,)).fetchone() or ("", "", "")
    keys = keys or S.keys()
    keep = S.sysprompt()
    chain = CHAIN.get(prov)
    try:
        text, price = S.snapshot(market, sym)
        text += S.related(sym) + bars_text(market, sym, "5m", 24) + bars_text(market, sym, "1m", 15)
        text += ("\nYour pending order: %s %s at %.6g, stop %.6g, take %.6g, placed %d minutes ago. Current price %.6g. "
                 "Your idea was: %s. %s Cancel condition you named: %s" % (side, typ, entry, stop, take, (time.time() - placed) / 60, px, *why))
        S.CTX.system = ENTRY_CHECK
        S.CTX.timeout = QUICK_WAIT
        if chain: CHAIN[prov] = QUICK
        asked = time.time()
        model, raw = ask(prov, keys, text)[:2]
        S.CTX.system = keep
        s = json.loads(re.search(r"\{.*\}", raw, re.S).group(0))
        if s.get("action") not in ("keep", "cancel"): raise ValueError("no action")
        sync(db)                        # the order may have filled while the model was thinking
        if db.execute("select state from trades where sid=?", (sid,)).fetchone()[0] != "pending" or touched(market, sym, side, typ, entry, asked):
            note_card(db, sid, "filled", "ответ пришел поздно, модель советовала %s: %s" % (
                "снять" if s["action"] == "cancel" else "оставить", str(s.get("reason", ""))[:300]), px, model)
        else:
            apply_order(db, row[:11], s, model, px, None)
    except Exception as e:
        code = re.search(r"HTTP(?: Error)? (\d{3})", str(e))
        log("entry check error", prov, sym, str(e)[:200])
        note_card(db, sid, "no answer", "%s: %s. Заявка оставлена как есть" % (prov, "ошибка " + code.group(1) if code else "нет ответа или ответ не разобран"), px)
    finally:
        S.CTX.system = S.CTX.timeout = None
        if chain: CHAIN[prov] = chain


def near_orders(db, keys=None):
    for row in db.execute("select sid,prov,market,sym,side,typ,price,stop,take,order_id,expire,t from trades where state='pending'").fetchall():
        sid, prov, market, sym, side, typ, entry, stop, take, oid, expire, placed = row
        try:
            if market == "forex" and (fx_closed() or not sym_open(sym) or rollover(entry=True, sym=sym)): continue
            risk = abs(entry - stop)
            if not risk or time.time() - placed < YOUNG: continue
            px = quote(prov, market, sym, "sell" if side == "buy" else "buy")     # the price the order fills at
            dist = abs(px - entry)
            if dist > FAR * risk: meta(db, "armed:%s" % sid, 1)
            if dist > NEAR * risk or ("chk", sid) in BUSY: continue
            last = meta(db, "chk:%s" % sid)
            if last and (not meta(db, "armed:%s" % sid) or time.time() - last < AGAIN): continue
            meta(db, "chk:%s" % sid, time.time()); meta(db, "armed:%s" % sid, 0)
            note_card(db, sid, "call", "цена подошла к заявке (%.6g, вход %.6g)" % (px, entry), px)
            log("entry check", prov, sym, side, typ, entry, "price", px)
            keys = keys or S.keys()
            submit(prov, lambda d, row=row, px=px: check_entry(d, row, px, keys), ("chk", sid))
        except Exception as e:
            log("entry check error", prov, sym, str(e)[:200])


_CXT = [0.0]
TF = {"touch": ("1m", 60), "1h": ("1h", 3600), "4h": ("4h", 14400)}


def levels(db, sid):
    """Numeric cancel levels of an order: the latest from an order review, else from the signal itself."""
    r = db.execute("select v from meta where k=?", ("cx:%s" % sid,)).fetchone()
    price = None
    try:
        if r: items = json.loads(r[0])
        else:
            raw, price = db.execute("select raw,price from signals where id=?", (sid,)).fetchone()
            items = json.loads(re.search(r"\{.*\}", raw, re.S).group(0)).get("cancel_levels")
    except Exception:
        return []
    out = []
    for x in (items if isinstance(items, list) else [])[:4]:
        try:
            ref, side, lvl, on = x["ref"], x["side"], float(x["price"]), x.get("on", "touch")
            if ref not in ("pair", "btc") or side not in ("above", "below") or on not in TF or lvl <= 0: continue
            if ref == "pair" and price and (price >= lvl if side == "above" else price <= lvl): continue   # true already when placed
            out.append((ref, side, lvl, on))
        except Exception:
            continue
    return out


def candles(sym, on, since):
    tf, sec = TF[on]
    return S.http("https://api.binance.com/api/v3/klines?symbol=%sUSDT&interval=%s&startTime=%d&limit=1000" % (sym, tf, since * 1000))


def fx_rows(sym, tf, since, way=0):
    """Candles from the broker's 1m recorder as [ms, o, high, low, close]. It stores mid prices;
    way=-1 gives bid, way=1 ask (half of the minute's mean spread)."""
    sec = TF[tf][1]
    c = sqlite3.connect("file:%s?mode=ro" % S.QDB, uri=True, timeout=2)
    raw = c.execute("select t,o,h,l,c,n,sp from bars where sym=? and t>=? order by t", (sym, since // sec * sec)).fetchall(); c.close()
    B = {}
    for t, o, h, l, cl, n, sp in raw:
        d = way * sp / n / 2 if n else 0
        z = t // sec * sec; b = B.get(z)
        B[z] = [b[0], b[1], max(b[2], h + d), min(b[3], l + d), cl + d] if b else [z * 1000, o + d, h + d, l + d, cl + d]
    return [B[z] for z in sorted(B)]


@locked
def cancel_rules(db):
    """Once a minute: pending orders are removed by the levels the model named, or when the take was reached without a fill."""
    if time.time() - _CXT[0] < 60: return
    _CXT[0] = time.time()
    markets = {x[0] for x in db.execute("select distinct market from trades where state='pending' and typ!='market'")}
    if "forex" in markets and (fx_closed() or broker_closed()): markets.discard("forex")
    if not markets: return
    if "crypto" in markets: sync_paper(db)      # a fill always comes first
    if "forex" in markets: sync_broker(db)
    db.commit()
    for sid, prov, market, sym, side, typ, take, placed, seen, oid in db.execute(
            "select sid,prov,market,sym,side,typ,take,t,seen,order_id from trades where state='pending' and typ!='market'").fetchall():
        try:
            if market not in markets or (market == "forex" and (not sym_open(sym) or rollover(entry=True, sym=sym))): continue
            why = None
            first = (placed // 60 + 1) * 60
            rules = levels(db, sid)
            if typ == "limit" and take: rules.append(("take", "above" if side == "buy" else "below", take, "touch"))
            for ref, way, lvl, on in rules:
                if ref == "btc" and market != "crypto": continue
                src = "BTC" if ref == "btc" else sym
                sec = TF[on][1]
                start = max(first, int(time.time()) - 60000) if on == "touch" else placed // sec * sec
                if market == "crypto": rows = candles(src, on, start)
                else:       # a take is an exit: a buy closes at bid, a sell at ask; model levels are compared with mid
                    rows = fx_rows(src, on, start, (-1 if side == "buy" else 1) if ref == "take" else 0)
                for row in rows:
                    ts = row[0] // 1000
                    if ts + sec > time.time() or (market == "crypto" and on == "touch" and ts > (seen or 0)): break
                    val = float(row[4]) if on != "touch" else float(row[2] if way == "above" else row[3])
                    if val >= lvl if way == "above" else val <= lvl:
                        why = "цена дошла до цели %.6g без входа" % lvl if ref == "take" else "%s %s %.6g (%s)" % (
                            src, "выше" if way == "above" else "ниже", lvl, "касание" if on == "touch" else "закрытие " + on)
                        break
                if why: break
            if why and market == "forex":
                st = call("DELETE", "/api/v1/accounts/%s/orders/%s" % (ACCS[prov], oid))[0]
                if st != 200:
                    log("bot cancel refused", sym, sid, st); continue
            if why:
                upd(db, sid, state="canceled", err="бот снял: " + why, t_out=int(time.time()))
                note_card(db, sid, "bot canceled", why)
                log("bot cancel", sym, sid, why)
        except Exception as e:
            log("cancel rules error", sym, str(e)[:200])


def on_event(db, prov, market, sym, sid, k, fill, peak, side, why_now, keys):
    answered = False
    try:
        text, price = S.snapshot(market, sym)
        answered = manage(db, prov, market, sym, text + why_now, price, keys)
    finally:
        meta(db, "auto:%s" % sid, 0 if answered else 1)
        if answered is False: guard(db, prov, market, sid, sym, k, fill, peak, quote(prov, market, sym, side), fill * 1e-6)   # None: manage has guarded
    sync(db)


def watch(db):
    if time.time() - _WATCHED[0] < 10: return
    _WATCHED[0] = time.time()
    keys = None
    for sid, prov, market, sym, side, fill, stop, stop0 in db.execute(
            "select sid,prov,market,sym,side,fill,stop,stop0 from trades where state='open' and fill is not null").fetchall():
        try:
            if market == "forex" and (fx_closed() or not sym_open(sym) or rollover(entry=True, sym=sym)): continue
            k = 1 if side == "buy" else -1
            risk = abs(fill - (stop0 or stop))
            if not risk: continue
            px = quote(prov, market, sym, side)
            profit = k * (px - fill)
            peak = max(profit, meta(db, "peak:%s" % sid)); meta(db, "peak:%s" % sid, peak)
            if peak < start_move(prov, market, sym, fill, risk) or time.time() - meta(db, "evt:%s" % sid) < EV_PAUSE: continue
            if ("evt", sid) in BUSY: continue
            if not meta(db, "evt:%s" % sid):
                event = "the profit has reached the first watch level"
            elif profit <= peak * (1 - EV_BACK) and peak > meta(db, "evback:%s" % sid):
                event = "a third of the peak profit has been given back"
                meta(db, "evback:%s" % sid, peak)
            else:
                continue
            meta(db, "evt:%s" % sid, time.time())
            note_card(db, sid, "call", "%s, прибыль %.2f R (пик %.2f R)" % (
                "отдана треть пика" if "third" in event else "прибыль дошла до уровня слежки", profit / risk, peak / risk), px)
            log("event", prov, sym, event, "peak", round(peak, 5), "now", round(profit, 5))
            db.execute("update trades set stop0=coalesce(stop0,stop), take0=coalesce(take0,take) where sid=?", (sid,)); db.commit()
            keys = keys or S.keys()
            text = ("\nWHY YOU ARE CALLED NOW: %s. Current price %.6g, entry %.6g, profit now %.2f R, peak profit %.2f R "
                    "(R = initial risk). Decide what to do with the stop, the take or the position." % (event, px, fill, profit / risk, peak / risk))
            submit(prov, lambda d, a=(prov, market, sym, sid, k, fill, peak, side, text, keys): on_event(d, *a), ("evt", sid))
        except Exception as e:
            log("watch error", prov, sym, str(e)[:200])
    cancel_rules(db)
    near_orders(db, keys)


ORDERS = """You review your own PENDING order (not filled yet) with full freedom of method. Decide: keep it or cancel it.
The order cannot be changed. Reply with ONE JSON object only:
{"action":"keep"|"cancel","reason":"1-2 sentences in Russian"}
You may add "cancel_levels" to set or replace the price levels the bot follows itself ("btc" is for crypto orders only):
[{"ref":"pair"|"btc","side":"above"|"below","price":number,"on":"touch"|"1h"|"4h"}] ("1h"/"4h" mean a candle close; any one cancels)."""


@locked
def apply_order(db, row, s, model, price, price_of):
    sid, prov, market, sym, side, typ, entry, stop, take, oid, expire = row
    if db.execute("select state from trades where sid=?", (sid,)).fetchone()[0] != "pending":
        note_card(db, sid, "filled", "ответ пришел, когда заявки уже нет: " + str(s.get("reason", ""))[:300], price, model); return
    act, note, result = s.get("action"), str(s.get("reason", ""))[:400], "keep"
    now = int(time.time())
    def drop():
        if market != "forex": return True
        return call("DELETE", "/api/v1/accounts/%s/orders/%s" % (ACCS[prov], oid))[0] == 200
    if s.get("cancel_levels"):
        db.execute("insert or replace into meta values(?,?)", ("cx:%s" % sid, json.dumps(s["cancel_levels"])))
    if act == "cancel":
        if drop():
            result = "canceled"; upd(db, sid, state="canceled", err="модель сняла заявку", t_out=now)
            db.execute("insert or replace into meta values(?,?)", ("cool:%s:%s" % (prov, sym), str(now + 12600)))
        else: result = "broker refused"
    db.execute("insert into manage values(?,?,?,?,?,?,?,?)", (now, sid, model, result, stop, take, price, note))
    db.commit(); log("order review", prov, sym, result)


def by_symbol(raw, syms):
    """Answer to a multi-order request; for one order the model may reply with a bare object."""
    j = json.loads(re.search(r"\{.*\}", raw, re.S).group(0))
    res = j.get("results") or [j]
    if len(syms) == 1 and len(res) == 1: return {syms[0]: res[0]}
    return {x.get("symbol"): x for x in res}


def review_orders(db, market, keys, price_of):
    """At each 4h close the model decides on every order that is still waiting."""
    sync(db)          # an order that has just filled or expired is not reviewed
    rows = db.execute("""select t.sid,t.prov,t.market,t.sym,t.side,t.typ,t.price,t.stop,t.take,t.order_id,t.expire,s.approach,s.reason,s.cancel_if
        from trades t join signals s on s.id=t.sid where t.state='pending' and t.market=? order by t.sid""", (market,)).fetchall()
    due = []
    for r in rows:
        sid, prov, _, sym, side, typ, entry, stop, take, oid, expire, how, why, cancel = r
        try: text, price = S.snapshot(market, sym)
        except Exception as ex:
            log("order data error", sym, str(ex)[:150]); continue
        tail = "PENDING ORDER: %s %s entry %s, stop %s, take %s, expires in %.1f h. Your idea was: %s. %s Your cancel condition: %s" % (
            side, typ, entry, stop, take, max(expire - time.time(), 0) / 3600, how, why, cancel or "none")
        due.append((r[:11], sym, price, text + memo(db, prov, market, sym) + "\n" + tail))
    began = int(time.time())

    def one(db, prov):
        mine = [d for d in due if d[0][1] == prov]
        ver, _, rules = lessons(db, book(prov, market))
        extra = "\n" + rules_text(db, prov, market)
        sfx = "/v%d" % ver if ver and prov not in NO_RULES else ""
        try:
            if is_gem(prov):              # one request for all Gemini orders: 20 requests a day per model
                S.CTX.system = ORDERS + '\nSeveral orders at once. Reply {"results":[{"symbol":"...", ...fields...}]}, one item per order.'
                model, raw = ask_one(prov, keys, "\n\n".join("=== %s ===\n%s" % (d[1], d[3]) for d in mine) + extra)[:2]
                got = by_symbol(raw, [d[1] for d in mine])
                for d in mine:
                    if d[1] in got: apply_order(db, d[0], got[d[1]], model + sfx, d[2], price_of)
            else:
                S.CTX.system = ORDERS
                for d in mine:
                    model, raw = ask_one(prov, keys, d[3] + extra)[:2]
                    apply_order(db, d[0], json.loads(re.search(r"\{.*\}", raw, re.S).group(0)), model + sfx, d[2], price_of)
                    time.sleep(30)
        except Exception as ex:
            log("order review error", prov, str(ex)[:200])
        for d in mine:                       # every order without an answer gets a line in its card
            sid = d[0][0]
            if not db.execute("select 1 from manage where sid=? and t>=? and model!='bot'", (sid, began)).fetchone():
                note_card(db, sid, "no answer", "%s: на разборе заявок ответа нет. Заявка оставлена, бот следит за уровнями отмены" % prov, d[2])


    in_queues({p: lambda d, p=p: one(d, p) for p in provs(market) if any(x[0][1] == p for x in due)})


def shadow(db, price_of):
    """Store what a managed trade would have given with its first stop and take, once that is known."""
    for sid, market, sym, side, fill, sl, tp, t_in in db.execute("""select sid,market,sym,side,fill,stop0,take0,t_in from trades
            where shadow is null and fill is not null and sid in(select sid from manage where result in('updated','closed'))""").fetchall():
        v, done = S.shadow_calc(market, sym, side, fill, sl, tp, t_in, price_of)
        if done: upd(db, sid, shadow=v)


def hourly(db, every=None):
    """After each 1h close: ask about trades that are in profit enough to move the stop to break-even. Losing ones are left alone.
    every="crypto": review all open crypto trades (at the 4h close while forex is open)."""
    due = []
    for prov, market, sym, side, fill, stop, take, why in db.execute("""select t.prov,t.market,t.sym,t.side,t.fill,t.stop,t.take,s.reason
            from trades t join signals s on s.id=t.sid where t.state='open' and t.fill is not null""").fetchall():
        if every and market != every: continue
        if market == "forex" and (fx_closed() or not sym_open(sym) or rollover(entry=True, sym=sym)): continue
        try:
            text, price = S.snapshot(market, sym)
            px = broker_price(prov, sym, "sell" if side == "buy" else "buy") if market == "forex" else price
        except Exception as e:
            log("hourly data error", sym, str(e)[:150]); continue
        gap = S.min_gap(sym, fill) if market == "forex" else fill * 0.002
        if not every and (px - fill) * (1 if side == "buy" else -1) < gap: continue
        due.append((prov, market, sym, text + memo(db, prov, market, sym), price, "%s %s filled at %s, stop %s, take %s. Idea: %s" % (sym, side, fill, stop, take, why)))
    if not due: return
    keys = S.keys()
    BATCH.clear()

    def one(db, prov):
        mine = [d for d in due if d[0] == prov]
        if is_gem(prov):                      # one request for all trades of a Gemini participant
            try:
                S.CTX.system = MANAGE + '\nSeveral trades at once. Reply {"results":[{"symbol":"...", ...fields...}]}, one item per trade.'
                model, raw, ti, to = ask_one(prov, keys, "\n\n".join("=== %s ===\n%s%s\nOPEN TRADE: %s" % (d[2], d[3], S.related(d[2]), d[5]) for d in mine))
                for item in json.loads(re.search(r"\{.*\}", raw, re.S).group(0))["results"]:
                    BATCH[(prov, item.pop("symbol", None))] = (model, json.dumps(item, ensure_ascii=False), 0, 0)
            except Exception as e:
                for d in mine: BATCH[(prov, d[2])] = "batch: " + str(e)[:300]
            finally:
                S.CTX.system = None
        for n, (_, market, sym, text, price, _) in enumerate(mine):
            CUR.sym = sym
            db.execute("update trades set stop0=coalesce(stop0,stop), take0=coalesce(take0,take) where prov=? and market=? and sym=? and state='open'", (prov, market, sym)); db.commit()
            manage(db, prov, market, sym, text, price, keys)
            CUR.sym = None
            sync(db)
            if prov in GROQ and n < len(mine) - 1: time.sleep(30)

    db.commit()
    in_queues({p: lambda d, p=p: one(d, p) for p in {x[0] for x in due}})


def cycle(db):
    market = "crypto" if fx_closed() else "forex"
    keys = S.keys(); prices = {}

    def price_of(x):
        if x not in prices: prices[x] = S.candles("forex", x, "1h")[-1][4]
        return prices[x]

    review(db, keys)
    try: review_unfilled(db, keys)
    except Exception as e: log("order lessons error", str(e)[:200])
    try: shadow(db, price_of)
    except Exception as e: log("shadow error", str(e)[:200])
    try: review_orders(db, market, keys, price_of)
    except Exception as e: log("order review error", str(e)[:200])
    live = [x[0] for x in db.execute("select distinct sym from trades where market=? and state in('pending','open')", (market,))]
    syms = [x for x in S.FX + sorted(set(live) - set(S.FX)) if sym_open(x)] if market == "forex" else S.CRYPTO + sorted(set(live) - set(S.CRYPTO))     # removed pairs stay until their trades end
    BATCH.clear()
    parts = provs(market)
    count = "select count(*) from trades where prov=? and market=? and state in('pending','open')"
    # who looks for an entry where is decided before the queues start, from the same state for everybody
    plan = {p: {x for x in syms if x in (S.FX if market == "forex" else S.CRYPTO) and watches(p, x) and not skipped(db, p, x)
                and not db.execute(count + " and sym=?", (p, market, x)).fetchone()[0]} for p in parts}
    held = {p: {x[0] for x in db.execute("select sym from trades where prov=? and market=? and state='open'", (p, market))} for p in parts}
    batches = {}          # symbols a participant put aside leave no holes in its batches
    for gp in filter(is_gem, parts):
        batches[gp] = [x for x in syms if x in held[gp] or not skipped(db, gp, x)]
    shots = {}            # sym -> (time, text, price): queues that reach a symbol together see the same data

    def shot(market, sym):
        with S.SNAP:
            got = shots.get(sym)
            if not got or time.time() - got[0] > 120:
                got = shots[sym] = (time.time(),) + tuple(S.snapshot(market, sym)[:2])
            prices[sym] = got[2]
            return got[1], got[2]

    def one(db, prov):
        mine = batches.get(prov, [])
        for i in range(0, len(mine), CHUNK): ask_batch(db, keys, market, prov, mine[i:i + CHUNK])
        asked = False
        for sym in syms:
            entry = sym in plan[prov] and db.execute(count, (prov, market)).fetchone()[0] < MAXN
            manage_it = sym in held[prov]
            if not entry and not manage_it: continue
            if asked and prov in GROQ: time.sleep(30)          # tokens per minute, counted per model
            CUR.sym = sym
            try:
                text, price = shot(market, sym)
            except Exception as e:
                log(sym, "data error", e); continue
            asked = True
            if manage_it:      # every 4h all open trades are reviewed, losing ones too
                db.execute("update trades set stop0=coalesce(stop0,stop), take0=coalesce(take0,take) where prov=? and sym=? and state='open'", (prov, sym)); db.commit()
                manage(db, prov, market, sym, text, price, keys)
                sync(db)
                continue
            s, raw, ti, to, model, r = {}, "", None, None, prov, 0.0
            try:
                ver, _, rules = lessons(db, book(prov, market))
                sent = text + memo(db, prov, market, sym) + rules_text(db, prov, market)
                model, raw, ti, to = ask(prov, keys, sent)
                if ver and prov not in NO_RULES and not is_gem(prov): model += "/v%d" % ver
                s = json.loads(re.search(r"\{.*\}", raw, re.S).group(0))
                px = price
                if market == "crypto": px = price = quote(prov, market, sym, "buy")
                if market == "forex" and s.get("action") != "none" and s.get("side") in ("buy", "sell"):
                    px = broker_price(prov, sym, s["side"])
                ok, note, r = S.check(market, sym, s, px, price_of)
                if ok and market == "forex" and s.get("action") != "none" and (not sym_open(sym) or rollover(entry=True, sym=sym)):
                    ok, note = False, "инструмент закрыт или скоро закрывается"
                if ok and market == "forex" and s.get("action") != "none":
                    full = over_budget(db, prov, sym, s["side"], r, price_of)
                    if full: ok, note = False, full
                status = "none" if s.get("action") == "none" else "accepted" if ok else "rejected"
                if status == "none": note = set_skip(db, prov, sym, s)
            except Exception as e:
                status, note = "error", str(e)[:600]
            cur = db.execute("insert into signals values(null,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                             (int(time.time()), market, sym, prov + ":" + model, s.get("action"), s.get("side"), s.get("order_type"),
                              s.get("entry"), s.get("stop"), s.get("take"), s.get("ttl_hours"), str(s.get("cancel_if", "")),
                              str(s.get("approach", "")), str(s.get("reason", "")), price, r, status, note, ti, to, text, raw))
            db.commit(); log(sym, prov, model, status, note)
            if status == "accepted":
                try: place(db, cur.lastrowid, prov, market, sym, s, price)
                except Exception as e: log("place error", str(e)[:200])
                sync(db)

    db.commit()
    in_queues({p: lambda d, p=p: one(d, p) for p in parts})
    sync(db)
    if market == "forex": hourly(db, "crypto")      # open crypto trades stay managed after forex reopens


def watch_loop():
    """Own process: a model called on an event does not wait for the cycle or the hourly review, and the
    request settings (system prompt, timeout, model chain) are not shared with them."""
    db = init()
    while True:
        try: sync(db); watch(db)
        except Exception as e: log("watch error", str(e)[:200])
        time.sleep(15)


def start_watch():
    p = multiprocessing.get_context("spawn").Process(target=watch_loop, daemon=True); p.start()
    return p


def main():
    db = init()
    watcher = start_watch()
    threading.Thread(target=fast_loop, daemon=True).start()
    threading.Thread(target=HK.loop, args=(sys.modules[__name__],), daemon=True).start()
    while True:
        try:
            if not watcher.is_alive(): log("watch process restarted"); watcher = start_watch()
            sync(db)
            slot = str(int(time.time() - 780) // 14400)      # 13 minutes after the 4h close: futures volume is published by then
            last = db.execute("select v from meta where k='slot'").fetchone()
            if not last or last[0] != slot:
                # the slot counts as done only after the cycle: a restart in the middle runs it again, twice at most
                r = db.execute("select v from meta where k='try'").fetchone()
                n = int(r[0].split(":")[1]) if r and r[0].split(":")[0] == slot else 0
                if n < 2:
                    db.execute("insert or replace into meta values('try',?)", ("%s:%d" % (slot, n + 1),)); db.commit()
                    cycle(db)
                db.execute("insert or replace into meta values('slot',?)", (slot,)); db.commit()
            hour = str(int(time.time() - 720) // 3600)      # 12 minutes after the 1h close (volume), before the 4h cycle
            last = db.execute("select v from meta where k='hour'").fetchone()
            if not last or last[0] != hour:
                db.execute("insert or replace into meta values('hour',?)", (hour,)); db.commit()
                hourly(db)
        except Exception as e:
            log("error", str(e)[:200])
        time.sleep(15)


if __name__ == "__main__":
    main()
