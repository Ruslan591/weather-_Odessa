#!/usr/bin/env python3
"""Claude Haiku, paper crypto only. Own schedule: every pair once a day after the daily close and when a 24h range
appears. Gets digits and a picture, may place up to 4 orders on a pair (first fill cancels the rest, see runner.sync_paper).
Trade management and order checks go through the runner's usual calls (runner.ask_one -> ask below)."""
import base64, io, json, re, sqlite3, time, urllib.request
import strategist as S
from PIL import Image, ImageDraw, ImageFont

PROV, MODEL = "haiku", "claude-haiku-5-5"
PRICE = (0.10 / 1e6, 0.50 / 1e6)     # USD per input / output token, prompts up to 100K
DAY_CAP = 0.10                       # USD a day: the balance is shared with the weather project
EVENTS_DAY, RANGE_N, RANGE_K, MAX_SYMS = 10, 24, 4.0, 5

ASK = """Комиссия 0.1%% за сторону. Стоп не ближе 0.5%% от входа, цель не меньше стопа. Заявки: buy_limit, sell_limit, buy_stop, sell_stop
(не больше одной каждого вида, в обе стороны можно); сработавшая первой снимает остальные по паре. Если входов нет, список пуст.
Ответь только JSON: {"view":"1-2 предложения","orders":[{"type":"","entry":0,"stop":0,"take":0,"ttl_hours":12,"why":"коротко",
"cancel_levels":[{"ref":"pair","side":"above или below","price":0,"on":"touch, 1h или 4h"}]}]}. Тексты по-русски."""


def meta(db, k, v=None):
    if v is None:
        r = db.execute("select v from meta where k=?", (k,)).fetchone()
        return r[0] if r else ""
    db.execute("insert or replace into meta values(?,?)", (k, str(v))); db.commit()


def spent():
    c = sqlite3.connect(S.DB, timeout=30)
    try:
        r = c.execute("select v from meta where k=?", ("hspend:" + time.strftime("%Y-%m-%d", time.gmtime()),)).fetchone()
        return float(r[0]) if r else 0.0
    finally:
        c.close()


def add_spend(usd):
    c = sqlite3.connect(S.DB, timeout=30)
    k = "hspend:" + time.strftime("%Y-%m-%d", time.gmtime())
    c.execute("insert or ignore into meta values(?,'0')", (k,))
    c.execute("update meta set v=cast(v as real)+? where k=?", (usd, k)); c.commit(); c.close()


def kl(sym, tf, n):
    now = time.time() * 1000
    k = S.http("https://api.binance.com/api/v3/klines?symbol=%sUSDT&interval=%s&limit=%d" % (sym, tf, n + 1))
    return [(x[0], float(x[1]), float(x[2]), float(x[3]), float(x[4]), float(x[5])) for x in k if x[6] < now][-n:]


def txt(k):
    return "time_utc,open,high,low,close,volume\n" + "\n".join(
        "%s,%g,%g,%g,%g,%d" % (time.strftime("%Y-%m-%d %H:%M", time.gmtime(x[0] / 1000)), *x[1:]) for x in k)


def ema(v, n):
    out, e = [], v[0]
    for x in v:
        e += (x - e) * 2 / (n + 1)
        out.append(e)
    return out


def atr(k, n=14):
    tr = [max(b[2] - b[3], abs(b[2] - a[4]), abs(b[3] - a[4])) for a, b in zip(k, k[1:])][-n:]
    return sum(tr) / len(tr)


def rsi(k):
    d = [b[4] - a[4] for a, b in zip(k, k[1:])]
    up = sum(max(x, 0) for x in d[:14]) / 14
    dn = sum(max(-x, 0) for x in d[:14]) / 14
    for x in d[14:]:
        up, dn = (up * 13 + max(x, 0)) / 14, (dn * 13 + max(-x, 0)) / 14
    return 100 - 100 / (1 + up / dn) if dn else 100


def chart(sym, tf, k, show, levels, emas):
    W, H, R, T = 1500, 800, 110, 40
    closes = [x[4] for x in k]
    lines = [(ema(closes, n)[-show:], c) for n, c in emas]
    k = k[-show:]
    lo, hi = min(x[3] for x in k), max(x[2] for x in k)
    pad = (hi - lo) * 0.05 or hi * 0.001
    lo, hi = lo - pad, hi + pad
    vmax = max(x[5] for x in k) or 1
    y = lambda p: T + (hi - p) / (hi - lo) * (H - T - 150)
    step = (W - R) / len(k)
    im = Image.new("RGB", (W, H), (19, 23, 34))
    d = ImageDraw.Draw(im)
    try:
        f = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", 18)
    except OSError:
        f = ImageFont.load_default()
    for i in range(7):
        p = lo + (hi - lo) * i / 6
        d.line([(0, y(p)), (W - R, y(p))], fill=(50, 56, 72))
        d.text((W - R + 8, y(p) - 10), "%.4g" % p, fill=(220, 220, 220), font=f)
    for name, p in levels:
        if lo < p < hi:
            d.line([(0, y(p)), (W - R, y(p))], fill=(200, 170, 60))
            d.text((4, y(p) - 20), "%s %g" % (name, p), fill=(230, 200, 90), font=f)
    for i, b in enumerate(k):
        x = i * step + step / 2
        col = (38, 166, 154) if b[4] >= b[1] else (239, 83, 80)
        top, low = y(max(b[1], b[4])), y(min(b[1], b[4]))
        d.line([(x, y(b[2])), (x, y(b[3]))], fill=col)
        d.rectangle([x - step * 0.35, top, x + step * 0.35, max(low, top + 1)], fill=col)
        d.rectangle([x - step * 0.35, H - 25 - b[5] / vmax * 110, x + step * 0.35, H - 25], fill=col)
        if i % (len(k) // 6 or 1) == 0:
            d.text((x, H - 22), time.strftime("%d.%m %H:%M", time.gmtime(b[0] / 1000)), fill=(180, 180, 180), font=f)
    for vals, col in lines:
        d.line([(i * step + step / 2, y(v)) for i, v in enumerate(vals)], fill=col, width=2)
    d.line([(0, y(k[-1][4])), (W - R, y(k[-1][4]))], fill=(120, 200, 255))
    d.text((W - R + 8, y(k[-1][4]) - 10), "%g" % k[-1][4], fill=(120, 200, 255), font=f)
    d.text((10, 8), "%sUSDT %s, UTC, EMA blue 50%s, volume" % (sym, tf, ", orange 200" if len(emas) > 1 else ""), fill=(255, 255, 255), font=f)
    return im


def picture(im):
    b = io.BytesIO()
    im.save(b, "PNG")
    return {"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": base64.b64encode(b.getvalue()).decode()}}


def data(sym, event=""):
    """Pictures and digits for an entry decision. Returns (content blocks, text, price)."""
    d1, h4, h1, m15 = kl(sym, "1d", 120), kl(sym, "4h", 400), kl(sym, "1h", 300), kl(sym, "15m", 200)
    btc = kl("BTC", "1h", 24)
    wk = {}
    for x in d1:
        wk.setdefault(time.strftime("%G-%V", time.gmtime(x[0] / 1000)), []).append(x)
    weeks = [wk[w] for w in sorted(wk)]
    pw, day = weeks[-2], d1[-1]
    levels = [("day H", day[2]), ("day L", day[3]), ("week H", max(x[2] for x in pw)), ("week L", min(x[3] for x in pw))]
    sw = []
    for i in range(len(h4) - 120, len(h4) - 5):
        w = h4[i - 5:i + 6]
        if h4[i][2] == max(x[2] for x in w): sw.append("high %g" % h4[i][2])
        if h4[i][3] == min(x[3] for x in w): sw.append("low %g" % h4[i][3])
    info = []
    for name, k in (("1d", d1), ("4h", h4), ("1h", h1), ("15m", m15)):
        c = [x[4] for x in k]
        info.append("%s: ATR14 %.4g, RSI14 %.0f, EMA50 %.5g%s" % (
            name, atr(k), rsi(k), ema(c, 50)[-1], ", EMA200 %.5g" % ema(c, 200)[-1] if len(c) >= 200 else ""))
    month = [x for x in d1 if time.gmtime(x[0] / 1000)[:2] == time.gmtime()[:2]]
    info.append("prev day H/L/C %g/%g/%g; prev week H/L/C %g/%g/%g; week open %g; month open %s" % (
        day[2], day[3], day[4], levels[2][1], levels[3][1], pw[-1][4], weeks[-1][0][1], month[0][1] if month else "n/a"))
    info.append("4h swings (last 20 days): " + ", ".join(sw[-10:]))
    try:
        pr = S.http("https://fapi.binance.com/fapi/v1/premiumIndex?symbol=%sUSDT" % sym)
        oi = S.http("https://fapi.binance.com/futures/data/openInterestHist?symbol=%sUSDT&period=4h&limit=12" % sym)
        info.append("funding %.4f%%; open interest 4h (old->new): %s" % (
            float(pr["lastFundingRate"]) * 100, " ".join("%d" % float(x["sumOpenInterest"]) for x in oi)))
    except Exception:
        info.append("funding/open interest: n/a")
    try:
        dp = S.http("https://api.binance.com/api/v3/depth?symbol=%sUSDT&limit=1000" % sym)
        bid, ask_ = float(dp["bids"][0][0]), float(dp["asks"][0][0])
        info.append("order book within 0.5%%: bids %d USD, asks %d USD" % (
            sum(float(p) * float(q) for p, q in dp["bids"] if float(p) >= bid * 0.995),
            sum(float(p) * float(q) for p, q in dp["asks"] if float(p) <= ask_ * 1.005)))
    except Exception:
        info.append("order book: n/a")
    try:
        info.append(S.calendar(sym) or "calendar: no important events ahead")
    except Exception:
        info.append("calendar: n/a")
    price = S.live(sym)
    info.append("CURRENT PRICE NOW: %g (the last closed candles are older)" % price)
    pic = (chart(sym, "1h", h1, 120, levels, [(50, (80, 140, 255))]) if event else
           chart(sym, "4h", h4, 200, levels, [(50, (80, 140, 255)), (200, (255, 150, 40))]))
    text = "\n\n".join(["1D\n" + txt(d1[-30:]), "4H\n" + txt(h4[-60:]), "1H\n" + txt(h1[-24:]), "15M\n" + txt(m15[-32:]),
                        "BTCUSDT 1H\n" + txt(btc), "INFO\n" + "\n".join(info)])
    head = "%s %sUSDT (Binance), сейчас %s UTC.%s Картинка и цифры.\n%s\n\n" % (
        "Вызов по событию:" if event else "Плановый разбор", sym, time.strftime("%Y-%m-%d %H:%M", time.gmtime()),
        " " + event if event else "", ASK.replace('%%', '%'))
    return [picture(pic), {"type": "text", "text": head + text}], head + text, price


def call(content, system=None, effort="medium", timeout=200):
    if spent() >= DAY_CAP: raise RuntimeError("haiku: daily spend limit %.2f USD" % DAY_CAP)
    key = S.keys().get("ANTHROPIC_API_KEY")
    if not key: raise RuntimeError("no ANTHROPIC_API_KEY")
    body = {"model": MODEL, "max_tokens": 10000, "output_config": {"effort": effort}, "messages": [{"role": "user", "content": content}]}
    if system: body["system"] = system
    req = urllib.request.Request("https://api.anthropic.com/v1/messages", data=json.dumps(body).encode(),
                                 headers={"x-api-key": key, "anthropic-version": "2023-06-01", "content-type": "application/json"})
    r = json.load(urllib.request.urlopen(req, timeout=timeout))
    ti, to = r["usage"]["input_tokens"], r["usage"]["output_tokens"]
    add_spend(ti * PRICE[0] + to * PRICE[1])
    return "".join(b.get("text", "") for b in r["content"]), ti, to


def ask(text, system):
    """Used by the runner for managing a trade and checking a pending order before it fills."""
    content = [{"type": "text", "text": text}]
    m = re.search(r"Symbol: (\w+)\.", text)
    if m and "Your pending order" in text:
        try: content.insert(0, picture(chart(m.group(1), "5m", kl(m.group(1), "5m", 170), 120, [], [(50, (80, 140, 255))])))
        except Exception: pass
    return call(content, system, "low", S.timeout())


def flat_range(sym):
    """Last 24 closed 1h candles inside a narrow corridor: (low, high) or None."""
    h = kl(sym, "1h", 125)
    win = h[-RANGE_N:]
    hi, lo = max(x[2] for x in win), min(x[3] for x in win)
    return (lo, hi) if hi - lo <= RANGE_K * atr(h, 100) else None


def analyze(R, db, sym, event=""):
    count = "select count(*) from trades where prov=? and market='crypto' and state=? and sym=?"
    if db.execute(count, (PROV, "open", sym)).fetchone()[0]: return
    busy = {x[0] for x in db.execute("select sym from trades where prov=? and market='crypto' and state in('pending','open')", (PROV,))}
    if sym not in busy and len(busy) >= MAX_SYMS: return
    raw, ti, to, text, price, j, err = "", None, None, "", 0.0, {}, None
    try:
        content, text, price = data(sym, event)
        raw, ti, to = call(content)
        j = json.loads(re.search(r"\{.*\}", raw, re.S).group(0))
        price = S.live(sym)
    except Exception as e:
        err = str(e)[:300]
    now = int(time.time()); view = str(j.get("view", ""))
    def signal(s, status, note, risk=0.0, tok=(None, None)):
        cur = db.execute("insert into signals values(null,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                         (now, "crypto", sym, PROV + ":" + MODEL, s.get("action"), s.get("side"), s.get("order_type"),
                          s.get("entry"), s.get("stop"), s.get("take"), s.get("ttl_hours"), "",
                          "событие" if event else "план", s.get("why") or view, price, risk, status, note, tok[0], tok[1],
                          text, json.dumps(s, ensure_ascii=False) if s else raw))
        db.commit(); R.log(sym, PROV, status, note)
        return cur.lastrowid
    if err:
        signal({}, "error", err, tok=(ti, to)); return
    for sid, in db.execute("select sid from trades where prov=? and market='crypto' and sym=? and state='pending'", (PROV, sym)).fetchall():
        R.upd(db, sid, state="canceled", t_out=now, err="модель заменила заявки новым разбором")
    orders = [o for o in (j.get("orders") or []) if isinstance(o, dict)][:4]
    if not orders:
        signal({"action": "none"}, "none", "", tok=(ti, to)); return
    for n, o in enumerate(orders):
        side, _, typ = str(o.get("type", "")).lower().partition("_")
        s = dict(o, action="trade", side=side, order_type=typ, ttl_hours=o.get("ttl_hours") or 12)
        ok, note, risk = S.check("crypto", sym, s, price, lambda x: S.live(x))
        if ok and typ == "market": ok, note = False, "только лимитные и стоп-заявки"
        sid = signal(s, "accepted" if ok else "rejected", note, risk, (ti, to) if n == 0 else (None, None))
        if ok: R.place(db, sid, PROV, "crypto", sym, s, price)


def step(R, db):
    if not R.fx_closed(): return                  # new paper crypto orders only while forex is closed, as for the others
    day = time.strftime("%Y-%m-%d", time.gmtime(time.time() - 780))
    if meta(db, "hday") != day:                   # once a day, after the daily close; at the first start at once
        meta(db, "hday", day); meta(db, "hhour", int(time.time() - 60) // 3600)
        for sym in S.CRYPTO:
            analyze(R, db, sym)
            try:
                if flat_range(sym): meta(db, "hrange:" + sym, time.time())
            except Exception: pass
        return
    hour = int(time.time() - 60) // 3600
    if meta(db, "hhour") == str(hour): return
    meta(db, "hhour", hour)
    for sym in S.CRYPTO:
        try:
            box = flat_range(sym)
            if not box or time.time() - float(meta(db, "hrange:" + sym) or 0) < 86400: continue
            if int(meta(db, "hev:" + day) or 0) >= EVENTS_DAY: return
            meta(db, "hrange:" + sym, time.time()); meta(db, "hev:" + day, int(meta(db, "hev:" + day) or 0) + 1)
            analyze(R, db, sym, "Суточная проторговка %g - %g на часовых свечах." % box)
        except Exception as e:
            R.log("haiku event error", sym, str(e)[:200])


def loop(R):
    db = R.init()
    while True:
        try: step(R, db)
        except Exception as e: R.log("haiku error", str(e)[:200])
        time.sleep(30)
