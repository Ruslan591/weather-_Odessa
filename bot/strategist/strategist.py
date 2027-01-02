#!/usr/bin/env python3
"""Model strategist: models analyse the market, code checks risk, every signal is tagged with its model.
Usage: strategist.py [--dry] [forex|crypto]     (no orders are sent by this file)"""
import urllib.error
import datetime, functools, json, os, re, sqlite3, sys, threading, time, urllib.request
from zoneinfo import ZoneInfo

HERE = os.path.dirname(os.path.abspath(__file__))
DB = os.environ.get("STRAT_DB", HERE + "/journal.db")
KEYS = "/etc/strategist/keys.env"
MODELS = [("groq", "openai/gpt-oss-120b"), ("gemini", "gemini-helium")]
FX = "EURUSD GBPUSD USDJPY USDCHF USDCAD AUDUSD EURJPY EURAUD US500".split()   # 31.12: chosen by spread/range and correlation
CRYPTO = "ETH SOL XRP ZEC NEAR HYPE UNI LTC STRK".split()   # 31.12: volume, cost/range, correlation with BTC
T100 = 1798754400        # 2027-01-01 00:00 Odessa: forex demo accounts start with 100 USD, as a real account would
NEW = time.time() >= T100    # read at start: the service is restarted during the New Year closure
START = {"forex": 100.0 if NEW else 45.0, "crypto": 25.0}
MAX_RISK = 0.05 if NEW else 0.10    # share of the starting balance lost on one stop (forex)
MAX_TOTAL = 0.10         # forex from T100: all open and pending stops together, share of the account balance
MAX_OPEN = 5             # forex from T100: trades and orders at once on one account
MAX_SAME = 2             # forex from T100: trades in one direction on one currency
MIN_RR = 1.0
BARS = {"1d": 20, "4h": 48, "1h": 16}
TFMS = {"1d": 86400000, "4h": 14400000, "1h": 3600000, "15m": 900000, "5m": 300000, "1m": 60000}
# Extended data set, forex and crypto (30.12, asked from the models). STRAT_EXTRA=0 brings the old set back.
EXTRA = os.environ.get("STRAT_EXTRA", "1") == "1"
FXBARS = {"1d": 10, "4h": 20, "1h": 40, "15m": 20}
CAL_FILE = "/tmp/strat_calendar.json"
CAL_URL = "https://nfs.faireconomy.media/ff_calendar_thisweek.json"

SYSTEM = """You are a market analyst with full freedom of method. Study the data and decide whether there is a trade now.
"No trade" is a normal answer. Position size and money risk are handled by the bot, do not mention them.
Reply with ONE JSON object only:
{"action":"trade"|"none","side":"buy"|"sell","order_type":"market"|"limit"|"stop","entry":number,"stop":number,
"take":number,"ttl_hours":number,"cancel_if":"text","approach":"short name","reason":"1-3 sentences"}
For action none give only action, approach, reason and recheck_hours: a number from 4 to 48, after how many hours this
symbol is worth looking at again (4 if a trade may appear soon, larger if it is flat or far from any setup).
Limit and stop orders only: also turn your cancel condition into numbers, the field "cancel_levels": a list of
{"ref":"pair"|"btc","side":"above"|"below","price":number,"on":"touch"|"1h"|"4h"} ("1h"/"4h" mean a candle close; "btc" is for crypto orders only). The order is
cancelled when ANY of them happens. The bot follows these levels itself, also when you cannot be reached; cancel_if is only read by people.
The bot also cancels a limit order when the price reaches its take without filling it.
Write approach, reason and cancel_if in Russian. Keys and the values of action, side, order_type stay in English."""


TIMEOUT = 240

# Models are asked from several queues at once: the system prompt and the timeout of a request belong to its thread.
CTX = threading.local()
SNAP = threading.RLock()        # candles, their caches and the shortened data sets are shared by all threads


def sysprompt(): return getattr(CTX, "system", None) or SYSTEM
def timeout(): return getattr(CTX, "timeout", None) or TIMEOUT


def one_at_a_time(fn):
    @functools.wraps(fn)
    def run(*a, **k):
        with SNAP: return fn(*a, **k)
    return run


def http(url, data=None, headers=None):
    h = {"User-Agent": "strategist/1.0", "Content-Type": "application/json"}; h.update(headers or {})
    r = urllib.request.urlopen(urllib.request.Request(url, data=json.dumps(data).encode() if data else None, headers=h), timeout=timeout())
    return json.loads(r.read())


VOL = {"US500": 0.08}          # order volume, default 1000 units. US500: 0.01 risked only ~0.15 USD a trade, 0.08 is ~1.2 USD like a pair
_MID = {}


def tick(sym): return 0.01 if sym == "US500" else 0.001 if sym.endswith("JPY") else 0.00001


def min_gap(sym, price):
    """Smallest allowed distance of a stop from the price (forex account)."""
    return price * 0.001 if sym == "US500" else 0.1 if sym.endswith("JPY") else 0.001


def broker_mid(sym):
    """Mid price from the broker, cached for 3 s."""
    got = _MID.get(sym)
    if got and time.time() - got[0] < 3: return got[1]
    sys.path.insert(0, "/opt/trading-bot/fx")
    import fx_exec
    st, r = fx_exec.Api().call("GET", "/api/v1/accounts/92234291/instruments/%s/quote" % sym)
    q = (r.get("data") if isinstance(r, dict) else None) or {}
    if st != 200 or not q.get("bid_price"):
        if got and time.time() - got[0] < 900: return got[1]      # short broker outage
        raise RuntimeError("no broker quote %s" % sym)
    _MID[sym] = (time.time(), (float(q["bid_price"]) + float(q["ask_price"])) / 2)
    return _MID[sym][1]


def kl(sym, tf, n):
    """Forex account candles. US500: S&P futures (Yahoo ES=F) shifted to the broker price level."""
    sys.path.insert(0, "/opt/trading-bot/fx")
    os.environ.setdefault("KL_CACHE_DIR", "/tmp/klcache_strat")
    import market as fxm
    if sym != "US500": return fxm.kl(sym + "USDT", tf, n)
    fxm.YSPEC["US500"] = "ES=F"
    rows = fxm._kl_yahoo("US500USDT", tf, n)
    off = broker_mid(sym) - float(fxm._kl_yahoo("US500USDT", "1h", 1)[-1][4])
    return [[r[0]] + [float(x) + off for x in r[1:5]] + list(r[5:]) for r in rows]


def daily(rows):
    """Daily candles from hourly ones, a day ends at 17:00 New York. Yahoo forex dailies have a wrong close."""
    ny = ZoneInfo("America/New_York"); out = []
    for r in rows:
        d = datetime.datetime.fromtimestamp(int(r[0]) / 1000, ny) + datetime.timedelta(hours=7)
        b = int(datetime.datetime(d.year, d.month, d.day, tzinfo=datetime.timezone.utc).timestamp() * 1000)
        if not out or out[-1][0] != b: out.append([b, float(r[1]), float(r[2]), float(r[3]), float(r[4]), 1])
        else:
            c = out[-1]; c[2] = max(c[2], float(r[2])); c[3] = min(c[3], float(r[3])); c[4] = float(r[4]); c[5] += 1
    return [c[:5] for c in out if c[5] >= 6]      # drop weekend scraps


@one_at_a_time
def candles(market, sym, tf, n=None, vol=False):
    n = n or BARS[tf]
    if market == "crypto":
        rows = http("https://api.binance.com/api/v3/klines?symbol=%sUSDT&interval=%s&limit=%d" % (sym, tf, n + 1))
    else:
        if tf == "4h":
            rows = []
            for r in kl(sym, "1h", 400):
                b = int(r[0]) // TFMS[tf] * TFMS[tf]
                if not rows or rows[-1][0] != b: rows.append([b, float(r[1]), float(r[2]), float(r[3]), float(r[4])])
                else:
                    c = rows[-1]; c[2] = max(c[2], float(r[2])); c[3] = min(c[3], float(r[3])); c[4] = float(r[4])
        else:
            rows = daily(kl(sym, "1h", 800)) if tf == "1d" else kl(sym, tf, max(120, n + 1))
    now = time.time() * 1000
    closed = [[int(r[0])] + [float(x) for x in r[1:6 if vol else 5]] for r in rows if int(r[0]) + TFMS[tf] <= now]
    return closed[-n:]


QDB = "/opt/trading-bot/positions_fx/quotes.db"


def spread_info(sym):
    """Current bid/ask and recorded spreads. Candles are mid prices, so the model needs this separately."""
    try:
        if sym == "US500":
            sys.path.insert(0, "/opt/trading-bot/fx")
            import fx_exec
            r = fx_exec.Api().call("GET", "/api/v1/accounts/92234291/instruments/US500/quote")[1]["data"]
            bid, ask, t = float(r["bid_price"]), float(r["ask_price"]), int(r["ask_bid_price_time"])
            hist = []
        else:
            c = sqlite3.connect("file:%s?mode=ro" % QDB, uri=True, timeout=5)
            t, bid, ask = c.execute("select t,bid,ask from last where sym=?", (sym,)).fetchone()
            hist = c.execute("select t,sp/n from bars where sym=? and n>0 and t>? order by t", (sym, int(time.time()) - 14 * 86400)).fetchall()
            c.close()
        if time.time() - t > 600: return ""
        unit, name = (1.0, "points") if sym == "US500" else (0.01 if sym.endswith("JPY") else 0.0001, "pips")
        out = "Candles are MID prices. A buy fills at ask and its stop and take trigger on bid; a sell fills at bid and they trigger on ask.\n"
        out += "Quote now: bid %.6g ask %.6g, spread %.1f %s." % (bid, ask, (ask - bid) / unit, name)
        if hist:
            ny = ZoneInfo("America/New_York")
            last = sorted(v / unit for x, v in hist if x > time.time() - 86400)
            night = sorted(v / unit for x, v in hist if datetime.datetime.fromtimestamp(x, ny).hour in (17, 18))
            usual = sorted(v / unit for x, v in hist if 3 <= datetime.datetime.fromtimestamp(x, ny).hour < 13)
            if last and not EXTRA: out += " Last 24h: median %.1f, max %.1f." % (last[len(last) // 2], last[-1])
            if usual: out += " Usual in London/NY hours: %.1f." % usual[len(usual) // 2]
            if night: out += " Around the daily rollover (17:00-19:00 New York): median %.1f, 5%% of minutes above %.1f." % (night[len(night) // 2], night[int(len(night) * 0.95)])
        return out
    except Exception:
        return ""


FORCE_SINCE = 1798064100      # 23.12.2026 22:15 UTC: the close-before-rollover rule exists from here


def forced_moments(t_in, now):
    """(time, only_if_in_profit) of the forced forex closes a trade opened at t_in has met. Same as runner.rollover."""
    ny = ZoneInfo("America/New_York"); utc = datetime.timezone.utc; out = []
    d = datetime.datetime.fromtimestamp(t_in, utc).date()
    while d <= datetime.datetime.fromtimestamp(now, utc).date():
        if d.strftime("%m-%d") in ("12-24", "12-31"):
            out += [(datetime.datetime(d.year, d.month, d.day, h, tzinfo=utc).timestamp(), h == 16) for h in (16, 17)]
        elif d.weekday() < 5:
            out.append((datetime.datetime(d.year, d.month, d.day, 16, 40, tzinfo=ny).timestamp(), False))
        d += datetime.timedelta(days=1)
    return [(t, p) for t, p in out if t > max(t_in, FORCE_SINCE) and t <= now]


def price_at(sym, t, default):
    try:
        c = sqlite3.connect("file:%s?mode=ro" % QDB, uri=True, timeout=5)
        r = c.execute("select c from bars where sym=? and t<=? and t>? order by t desc limit 1", (sym, int(t), int(t) - 1800)).fetchone()
        c.close()
        return r[0] if r else default
    except Exception:
        return default


def shadow_calc(market, sym, side, fill, sl, tp, t_in, price_of, now=None):
    """Result of the trade with its first stop and take, no model management: (usd, finished)."""
    now = now or time.time(); k = 1 if side == "buy" else -1
    if market == "crypto":
        rows = http("https://api.binance.com/api/v3/klines?symbol=%sUSDT&interval=1h&limit=500" % sym); due = []
    else:
        rows = kl(sym, "1h", 500); due = forced_moments(t_in, now)

    def usd(p):
        v = risk_usd(market, sym, fill, p, price_of) * (1 if k * (p - fill) > 0 else -1)
        return round(v - (0.011 if market == "crypto" else 0), 4)

    def force(limit, default):
        while due and due[0][0] < limit:
            t, only_profit = due.pop(0); p = price_at(sym, t, default)
            if not only_profit or k * (p - fill) > 0: return usd(p)

    last = fill
    for r in rows:
        start = int(r[0]) / 1000
        if start < t_in: continue
        v = force(start + 1, float(r[1]))
        if v is not None: return v, True
        hi, lo = float(r[2]), float(r[3])
        out = sl if (lo <= sl if k == 1 else hi >= sl) else tp if (hi >= tp if k == 1 else lo <= tp) else None
        if out: return usd(out), True
        v = force(start + 3600, float(r[4]))
        if v is not None: return v, True
        last = float(r[4])
    v = force(now + 1, last)
    if v is not None: return v, True
    return usd(last), False


def ema(v, n):
    if len(v) < n: return []
    out = [sum(v[:n]) / n]; a = 2.0 / (n + 1)
    for x in v[n:]: out.append(out[-1] + a * (x - out[-1]))
    return out


def wilder(v, n):
    if len(v) < n: return None
    s = sum(v[:n]) / n
    for x in v[n:]: s = (s * (n - 1) + x) / n
    return s


def indicators(tf, rows):
    c = [r[4] for r in rows]
    if len(c) < 60: return ""
    emas = (9, 21, 50) if tf == "15m" else (20, 50)
    out = ["EMA%d %.6g" % (n, ema(c, n)[-1]) for n in emas]
    d = [b - a for a, b in zip(c, c[1:])]
    up, down = wilder([max(x, 0) for x in d], 14), wilder([max(-x, 0) for x in d], 14)
    out.append("RSI14 %.0f" % (100 * up / (up + down) if up + down else 50))
    tr = [max(r[2] - r[3], abs(r[2] - q[4]), abs(r[3] - q[4])) for q, r in zip(rows, rows[1:])]
    out.append("ATR14 %.3g" % wilder(tr, 14))
    if tf != "4h":
        slow = ema(c, 26); macd = [f - s for f, s in zip(ema(c, 12)[-len(slow):], slow)]; sig = ema(macd, 9)
        hist = [m - s for m, s in zip(macd[-len(sig):], sig)]
        out.append("MACD(12,26,9) %.3g signal %.3g, last 5 histogram %s" % (macd[-1], sig[-1], " ".join("%.2g" % x for x in hist[-5:])))
    if tf == "15m":
        m = sum(c[-20:]) / 20; sd = (sum((x - m) ** 2 for x in c[-20:]) / 20) ** 0.5
        out.append("Bollinger(20,2) %.6g / %.6g / %.6g" % (m - 2 * sd, m, m + 2 * sd))
    return "%s indicators at the last closed candle: %s." % (tf, ", ".join(out))


def calendar(sym, now=None):
    """Economic events of the symbol currencies for the next 48 hours."""
    now = now or time.time()
    try:
        if not os.path.exists(CAL_FILE) or now - os.path.getmtime(CAL_FILE) > 3 * 3600:
            try:
                rows = http(CAL_URL, headers={"User-Agent": "Mozilla/5.0"})
                with open(CAL_FILE, "w") as f: json.dump(rows, f)
            except Exception:
                if not os.path.exists(CAL_FILE) or now - os.path.getmtime(CAL_FILE) > 86400: raise
        with open(CAL_FILE) as f: rows = json.load(f)
        cur = ("USD",) if sym == "US500" or sym in CRYPTO else (sym[:3], sym[3:])
        got = []
        for x in rows:
            t = datetime.datetime.fromisoformat(x["date"]).timestamp()
            if x.get("country") in cur and x.get("impact") in ("High", "Medium", "Holiday") and now - 3600 <= t <= now + 48 * 3600:
                got.append((t, "%s UTC %s %s: %s" % (time.strftime("%d %H:%M", time.gmtime(t)), x["country"], x["impact"], x["title"])))
        return "Economic calendar, next 48h (this week only):\n" + ("\n".join(s for _, s in sorted(got)) or "no medium or high events")
    except Exception:
        return ""


def crypto_context(sym):
    """BTC with times, quote and order book, funding and open interest. A source that fails is left out."""
    out = []
    for tf, n in (("1h", 24), ("4h", 12)):
        try:
            out.append("BTC %s closes (day hour close): %s" % (tf, ", ".join(
                "%s %.6g" % (time.strftime("%d %H", time.gmtime(r[0] / 1000)), r[4]) for r in candles("crypto", "BTC", tf, n))))
        except Exception:
            pass
    try:
        d = http("https://api.binance.com/api/v3/depth?symbol=%sUSDT&limit=1000" % sym)
        bid, ask = float(d["bids"][0][0]), float(d["asks"][0][0]); mid = (bid + ask) / 2
        b = sum(float(q) for x, q in d["bids"] if float(x) >= mid * 0.995)
        a = sum(float(q) for x, q in d["asks"] if float(x) <= mid * 1.005)
        out.append("Quote now: bid %.6g ask %.6g. Order book within 0.5%%: bids %.0f%%, asks %.0f%% of the volume." % (bid, ask, 100 * b / (a + b), 100 * a / (a + b)))
    except Exception:
        pass
    try:
        f = http("https://fapi.binance.com/fapi/v1/premiumIndex?symbol=%sUSDT" % sym)
        out.append("Perpetual funding rate now: %.4f%% per 8h." % (100 * float(f["lastFundingRate"])))
    except Exception:
        pass
    try:
        oi = http("https://fapi.binance.com/futures/data/openInterestHist?symbol=%sUSDT&period=4h&limit=12" % sym)
        out.append("Open interest, coins, 4h steps, oldest first: " + " ".join("%.4g" % float(x["sumOpenInterest"]) for x in oi))
    except Exception:
        pass
    return out


# RoboForex gives no volume: take it from the CME futures (Yahoo, about 10 minutes late). Crosses trade too thinly there.
FUT = {"EURUSD": "6E=F", "GBPUSD": "6B=F", "USDJPY": "6J=F", "AUDUSD": "6A=F", "USDCAD": "6C=F", "USDCHF": "6S=F",
       "NZDUSD": "6N=F", "US500": "ES=F"}
_FUT = {}


def fut_volume(sym, tf, now=None):
    """{bar open ms: volume} of fully published bars; empty if there is no source."""
    now = now or time.time()
    if sym not in FUT: return {}
    iv, rng = ("15m", "5d") if tf == "15m" else ("60m", "1mo")
    try:
        got = _FUT.get((sym, iv))
        if not got or now - got[0] > 300:
            sys.path.insert(0, "/opt/trading-bot/fx")
            import market as fxm
            got = _FUT[(sym, iv)] = (now, fxm._yahoo(FUT[sym], iv, rng=rng))
        out = {}
        for r in got[1]:
            b = int(r[0]) // TFMS[tf] * TFMS[tf]
            if b + TFMS[tf] <= (got[0] - 600) * 1000: out[b] = out.get(b, 0) + r[5]
        return out
    except Exception:
        return {}


# 4h return correlation, 60 days to 30.12.2026
RELATED = {"EURUSD": [("GBPUSD", 0.86), ("USDCHF", -0.74), ("NZDUSD", 0.67)],
           "GBPUSD": [("EURUSD", 0.86), ("USDCHF", -0.71), ("USDCAD", -0.64)],
           "USDJPY": [("USDCHF", 0.63), ("CADJPY", 0.62)],
           "USDCHF": [("EURUSD", -0.74), ("GBPUSD", -0.71), ("USDJPY", 0.63)],
           "USDCAD": [("GBPUSD", -0.64), ("NZDUSD", -0.61)],
           "AUDUSD": [("AUDJPY", 0.80), ("NZDUSD", 0.71), ("GBPUSD", 0.60)],
           "EURJPY": [("GBPJPY", 0.86), ("CHFJPY", 0.63), ("EURUSD", 0.61)],
           "EURAUD": [("GBPAUD", 0.90), ("AUDUSD", -0.68), ("AUDJPY", -0.73)]}


# 4h return correlation with BTC, 60 days to 31.12.2026
BTC_CORR = {"ETH": 0.88, "SOL": 0.87, "XRP": 0.82, "ZEC": 0.61, "NEAR": 0.70, "HYPE": 0.72, "UNI": 0.76, "LTC": 0.69,
            "STRK": 0.19, "DOGE": 0.86, "ADA": 0.83, "LINK": 0.84, "AVAX": 0.79, "SUI": 0.83}


def related(sym):
    """How the pairs that usually move with this one have moved: for managing an open trade."""
    out = []
    market = "forex" if sym == "US500" or len(sym) == 6 else "crypto"
    rel = RELATED.get(sym, []) if market == "forex" else [("BTC", BTC_CORR[sym])] if sym in BTC_CORR else []
    for other, c in [(sym, None)] + rel:
        try:
            r = candles(market, other, "1h", 30)
            ch = lambda n: (r[-1][4] / r[-1 - n][4] - 1) * 100
            out.append("%s%s: last 4h %+.2f%%, last 24h %+.2f%%" % (other, " (this pair)" if c is None else " (correlation %+.2f)" % c, ch(4), ch(24)))
        except Exception:
            pass
    if len(out) < 2: return ""
    return ("\nRELATED PAIRS (price change): " + "; ".join(out) + ". If the related pairs confirm a move against your trade, "
            "it is a %s-wide move; if only this pair moves, the cause is specific to it." % ("currency" if market == "forex" else "market"))


def live(sym):
    return float(http("https://api.binance.com/api/v3/ticker/price?symbol=%sUSDT" % sym)["price"])


@one_at_a_time
def snapshot(market, sym):
    extra = EXTRA
    vol = extra and market == "crypto"
    if extra:
        full = {tf: candles(market, sym, tf, 200, vol) for tf in FXBARS}
        data = {tf: full[tf][-n:] for tf, n in FXBARS.items()}
    else:
        data = {tf: candles(market, sym, tf) for tf in BARS}
    if any(len(v) < 8 for v in data.values()):
        raise RuntimeError("not enough candles %s" % {k: len(v) for k, v in data.items()})
    text = ["Market: %s. Symbol: %s. UTC now: %s." % (market, sym, time.strftime("%Y-%m-%d %H:%M", time.gmtime()))]
    for tf, rows in data.items():
        text.append("%s closed candles, oldest first (day hour, open high low close%s):" % (tf, " volume" if vol else ""))
        fmt = "%d %H:%M" if tf == "15m" else "%d %H"
        fv = fut_volume(sym, tf) if extra and market == "forex" and tf != "1d" else {}
        if fv: text[-1] = text[-1].replace("close):", "close volume):")
        text += ["%s %.6g %.6g %.6g %.6g" % ((time.strftime(fmt, time.gmtime(r[0] / 1000)),) + tuple(r[1:5]))
                 + (" %.3g" % r[5] if vol else (" %.3g" % fv[r[0]] if fv.get(r[0]) else " -") if fv else "") for r in rows]
        if extra and tf != "1d":
            line = indicators(tf, full[tf])
            if line: text.append(line)
    if market == "forex":
        if extra:
            d = data["1d"][-1]
            text.append("Previous day high %.6g low %.6g." % (d[2], d[3]))
            if sym in FUT:
                text.append("Volume is that of the CME futures (S&P for US500, the currency future otherwise), in contracts: "
                            "compare bars with each other. '-' means the source has not published it yet (about 10 minutes late): "
                            "it is not low or zero activity, judge volume on the earlier bars.")
            cal = calendar(sym)
            if cal: text.append(cal)
        info = spread_info(sym)
        if info: text.append(info)
    if extra and market == "crypto":
        d = data["1d"][-1]
        text.append("Previous day high %.6g low %.6g." % (d[2], d[3]))
        text += crypto_context(sym)
        cal = calendar(sym)
        if cal: text.append(cal)
    elif market == "crypto":
        for ctx in ("BTC", "ETH"):
            text.append("%s 4h closes: %s" % (ctx, " ".join("%.6g" % r[4] for r in candles(market, ctx, "4h")[-12:])))
    if market == "crypto":
        text.append("Account fee: 0.1% of the trade value at entry and again at exit (0.2% round trip). A stop at the entry price "
                    "still loses the fee; a real break-even stop is 0.2% beyond the entry (above it for a buy, below it for a sell).")
    price = data["1h"][-1][4]
    if market == "crypto":                   # the last closed 1h candle can be an hour old
        price = live(sym)
        text.append("Current price %.6g." % price)
    return "\n".join(text), price


def keys():
    out = {}
    if os.path.exists(KEYS):
        for line in open(KEYS):
            k, _, v = line.strip().partition("=")
            if v: out[k] = v.strip()
    return out


QWEN_LAST = [0.0]


def ask_qwen(model, key, text):
    """Groq: 1000 output tokens a minute, 200K tokens a day. A longer answer is let through, then we wait accordingly.
    Without thinking only if the answer did not fit into 3000."""
    over = False             # Groq refuses a request whose expected answer is above 1000 tokens a minute
    for effort, limit in (("low", 3000), ("low", 1000), ("none", 1000)):
        if effort == "low" and limit == 1000 and not over: continue
        time.sleep(max(0, QWEN_LAST[0] - time.time()))         # QWEN_LAST = earliest time of the next request
        QWEN_LAST[0] = time.time() + 62
        try:
            r = http("https://api.groq.com/openai/v1/chat/completions",
                     {"model": model, "messages": [{"role": "system", "content": sysprompt()}, {"role": "user", "content": text}],
                      "max_completion_tokens": limit, "reasoning_effort": effort, "reasoning_format": "hidden"},
                     {"Authorization": "Bearer " + key})
        except urllib.error.HTTPError as e:
            body = ""
            try: body = e.read().decode()
            except Exception: pass
            why = re.sub(r"org_\w+", "org", body) or str(e)
            print("qwen refused:", why[:600], flush=True)
            if e.code == 429 and limit > 1000 and "output tokens per minute" in why:
                over = True; continue
            raise RuntimeError("HTTP %s: %s" % (e.code, why.split("in organization")[-1][:200]))
        u = r.get("usage", {})
        QWEN_LAST[0] = time.time() + max(62, (u.get("completion_tokens") or limit) * 0.06 + 5)
        c = r["choices"][0]
        if c.get("finish_reason") == "stop" and c["message"].get("content"): break
    else:
        raise RuntimeError("answer did not fit into the output limit")
    return c["message"]["content"], u.get("prompt_tokens"), u.get("completion_tokens")


def record_call(provider, model, sec, ok, err=""):
    """How long each model request took, the failed ones too. kind: check = the quick entry check, other = the rest."""
    try:
        c = sqlite3.connect(DB, timeout=5)
        c.execute("create table if not exists calls(t integer, prov text, model text, kind text, sec real, ok integer, err text)")
        c.execute("insert into calls values(?,?,?,?,?,?,?)", (int(time.time()), provider, model, "check" if timeout() < 240 else "other", round(sec, 1), ok, err))
        c.commit(); c.close()
    except Exception as e:
        print("record_call:", e, flush=True)


def ask(provider, model, key, text):
    start = time.time()
    try:
        out = ask_model(provider, model, key, text)
    except Exception as e:
        record_call(provider, model, time.time() - start, 0, str(e)[:120])
        raise
    record_call(provider, model, time.time() - start, 1)
    return out


def ask_model(provider, model, key, text):
    if provider == "qwen": return ask_qwen(model, key, text)
    if provider == "groq":
        r = http("https://api.groq.com/openai/v1/chat/completions",
                 {"model": model, "messages": [{"role": "system", "content": sysprompt()}, {"role": "user", "content": text}],
                  "max_completion_tokens": 3500, "reasoning_effort": "medium"}, {"Authorization": "Bearer " + key})
        u = r.get("usage", {})
        return r["choices"][0]["message"]["content"], u.get("prompt_tokens"), u.get("completion_tokens")
    r = http("https://generativelanguage.googleapis.com/v1beta/models/%s:generateContent" % model,
             {"system_instruction": {"parts": [{"text": sysprompt()}]}, "contents": [{"parts": [{"text": text}]}],
              "generationConfig": {"responseMimeType": "application/json"}}, {"x-goog-api-key": key})
    u = r.get("usageMetadata", {})
    out = "".join(p.get("text", "") for p in r["candidates"][0]["content"]["parts"])
    return out, u.get("promptTokenCount"), u.get("candidatesTokenCount", 0) + u.get("thoughtsTokenCount", 0)


def risk_usd(market, sym, entry, stop, price_of):
    """Loss at the stop with the minimum order size, in USD."""
    d = abs(entry - stop)
    if market == "crypto":
        return 5.5 * d / entry                      # minimum notional about 5 USDT
    if sym == "US500": return VOL[sym] * d
    loss = 1000 * d                                 # minimum volume 1000 units, in quote currency
    quote = sym[3:]
    if quote == "USD": return loss
    if sym[:3] == "USD": return loss / entry
    if quote in ("JPY", "CHF", "CAD"): return loss / price_of("USD" + quote)
    return loss * price_of(quote + "USD")


def check(market, sym, s, price, price_of):
    """Returns (ok, reason, risk in USD)."""
    if s.get("action") == "none": return True, "no trade", 0.0
    try:
        side, typ = s["side"], s["order_type"]
        e, sl, tp = float(s["entry"]), float(s["stop"]), float(s["take"])
    except (KeyError, TypeError, ValueError):
        return False, "bad format", 0.0
    if side not in ("buy", "sell") or typ not in ("market", "limit", "stop") or min(e, sl, tp) <= 0:
        return False, "bad format", 0.0
    k = 1 if side == "buy" else -1
    if typ == "market": e = price
    if not (k * (e - sl) > 0 and k * (tp - e) > 0): return False, "stop or take on the wrong side", 0.0
    if typ == "limit" and k * (price - e) < 0: return False, "limit is beyond the market", 0.0
    if typ == "stop" and k * (e - price) < 0: return False, "stop entry already passed", 0.0
    if abs(e - price) / price > (0.02 if market == "forex" else 0.15): return False, "entry too far from price", 0.0
    if abs(tp - e) / abs(e - sl) < MIN_RR: return False, "take smaller than stop", 0.0
    if abs(e - sl) / e < (0.0007 if market == "forex" else 0.005): return False, "stop too tight for costs", 0.0
    r = risk_usd(market, sym, e, sl, price_of)
    if r > (MAX_RISK if market == "forex" else 0.10) * START[market]: return False, "risk %.2f USD above limit" % r, r
    return True, "accepted", r


def journal():
    c = sqlite3.connect(DB)
    c.execute("""create table if not exists signals(id integer primary key, ts integer, market text, sym text, model text,
        action text, side text, order_type text, entry real, stop real, take real, ttl_hours real, cancel_if text,
        approach text, reason text, price real, risk_usd real, status text, note text, tok_in integer, tok_out integer,
        snapshot text, raw text)""")
    return c


def main():
    dry = "--dry" in sys.argv
    now = time.gmtime()
    fx_closed = (now.tm_wday == 5 or (now.tm_wday == 4 and now.tm_hour >= 21) or (now.tm_wday == 6 and now.tm_hour < 21)
                 or time.strftime("%m-%d", now) in ("12-25", "01-01"))
    market = next((a for a in sys.argv[1:] if a in ("forex", "crypto")), "crypto" if fx_closed else "forex")
    syms = FX if market == "forex" else CRYPTO
    k = keys(); db = journal(); prices = {}

    def price_of(sym):
        if sym not in prices: prices[sym] = candles("forex", sym, "1h")[-1][4]
        return prices[sym]

    for sym in syms:
        try:
            text, price = snapshot(market, sym); prices[sym] = price
        except Exception as e:
            print(sym, "data error:", e); continue
        if dry:
            print(market, sym, "price", price, "chars", len(text), "risk at 0.4%% stop %.2f" % risk_usd(market, sym, price, price * 0.996, price_of))
            continue
        for provider, model in MODELS:
            key = k.get(provider.upper() + "_API_KEY")
            if not key: continue
            tag = provider + ":" + model
            s, raw, ti, to, price_now = {}, "", None, None, price
            try:
                raw, ti, to = ask(provider, model, key, text)
                s = json.loads(re.search(r"\{.*\}", raw, re.S).group(0))
                ok, note, r = check(market, sym, s, price_now, price_of)
                status = "none" if s.get("action") == "none" else ("accepted" if ok else "rejected")
            except Exception as e:
                status, note, r = "error", str(e)[:200], 0.0
            db.execute("insert into signals values(null,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                       (int(time.time()), market, sym, tag, s.get("action"), s.get("side"), s.get("order_type"), s.get("entry"),
                        s.get("stop"), s.get("take"), s.get("ttl_hours"), str(s.get("cancel_if", "")), str(s.get("approach", "")),
                        str(s.get("reason", "")), price_now, r, status, note, ti, to, text, raw))
            db.commit()
            print(sym, tag, status, note)
        if len(k) and sym != syms[-1]: time.sleep(30)     # free tier: tokens per minute
    if not dry and not k: print("no keys in", KEYS)


if __name__ == "__main__":
    main()
