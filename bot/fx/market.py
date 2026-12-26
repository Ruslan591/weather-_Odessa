# -*- coding: utf-8 -*-
"""market.py -- слой «рынок» для форекс-счёта (fx): свечи и цены в формате Binance klines.
Код канала (pos.py, chan_orders.py, acct_api.py, live_web.py) остаётся как у крипто-счёта «Регрессия» и ходит за свечами через pos.kl(sym, tf, limit, start).
Внутренний идентификатор пары остаётся «<ПАРА>USDT» (EURUSDUSDT): суффикс USDT здесь только метка формата, при запросе отбрасывается.
Источник: Yahoo Finance chart API (неофициальный, бесплатный), 1m/5m/15m/30m/1h/1d напрямую, 2h/4h/6h собираются из 1h.
Строка свечи как у Binance: [openTime_ms, o, h, l, c, volume, closeTime_ms, 0, 0, 0, 0, 0]; последняя может быть формирующейся (код сам отбрасывает незакрытые).
Объём у форекса Yahoo не даёт (0): отношения объёма в коде при нулевой сумме дают None, на решения не влияют.
BTC и ETH в теневых трендах крипто-кода подменяются парами EURUSD и GBPUSD (ALIAS): тени на решения не влияют.
Чистые функции без записи на диск; ошибки сети -> исключение (как у urllib в крипто-версии)."""
import json, os, sqlite3, threading, time, urllib.parse, urllib.request
try: import fx_sched as _fs
except Exception:
    class _fs: closed_by_schedule = staticmethod(lambda t=None: False)

PAIRS = os.environ.get("FX_PAIRS", "EURUSD GBPUSD USDJPY AUDUSD USDCAD USDCHF NZDUSD EURJPY GBPJPY EURGBP").split()
ALIAS = {"BTC": "EURUSD", "ETH": "GBPUSD"}
IVSEC = {"1m": 60, "5m": 300, "15m": 900, "30m": 1800, "1h": 3600, "2h": 7200, "4h": 14400, "6h": 21600, "1d": 86400}
# (интервал Yahoo, range, TTL кэша с) для базовых рядов; агрегируемые берут 1h
SRC = {"1m": ("1m", "2d", 8), "5m": ("5m", "7d", 15), "15m": ("15m", "30d", 30), "30m": ("30m", "30d", 40), "1h": ("60m", "6mo", 120), "1d": ("1d", "5y", 600)}
MAXWIN = {"1m": 6.5 * 86400, "5m": 55 * 86400, "15m": 55 * 86400, "30m": 55 * 86400, "1h": 700 * 86400, "1d": 3000 * 86400}
HOSTS = ("query1.finance.yahoo.com", "query2.finance.yahoo.com")
UA = "Mozilla/5.0"      # с VPS Yahoo отдаёт 429 на длинный Chrome-UA и на пустой UA, на короткий Mozilla/5.0 отвечает (проверено 2026-12-14)
_lock = threading.Lock(); _cache = {}; _keylock = {}; _gap = [0.0]; _sem = threading.Semaphore(int(os.environ.get("FX_PAR", "4")))


def base(sym):
    """'EURUSDUSDT' / 'EURUSD' / 'BTCUSDT' -> 'EURUSD'."""
    s = str(sym).upper()
    if s.endswith("USDT") and len(s) > 4: s = s[:-4]
    return ALIAS.get(s, s)


QDB = os.environ.get("FX_QDB", "/opt/trading-bot/positions_fx/quotes.db")
MODE = os.environ.get("FX_SRC", "yahoo")      # yahoo: только Yahoo; broker: история Yahoo (сдвинутая на уровень брокера) + свечи из котировок брокера (fx_quotes.py)
YSPEC = {"XAUUSD": "GC=F"}      # у Yahoo нет спотового XAUUSD=X (404): золото берём фьючерсом COMEX GC=F (есть ежедневный перерыв около часа)


def ysym(sym):
    b = base(sym); return YSPEC.get(b, b + "=X")


def _http(url):
    last = None
    for a in range(3):
        try:
            with _lock:    # не чаще одного запроса к Yahoo в 0.1 с (общий предохранитель от 429)
                w = _gap[0] + 0.1 - time.time()
                if w > 0: time.sleep(w)
                _gap[0] = time.time()
            rq = urllib.request.Request(url, headers={"User-Agent": UA})
            with urllib.request.urlopen(rq, timeout=20) as r: return json.loads(r.read().decode("utf-8"))
        except Exception as e:
            last = e; time.sleep(0.6 * (a + 1))
    raise RuntimeError("yahoo: %s" % last)


def _yahoo(ys, iv, rng=None, p1=None, p2=None):
    q = {"interval": iv, "includePrePost": "false", "events": "div,splits"}
    if p1 is not None: q["period1"] = int(p1); q["period2"] = int(p2)
    else: q["range"] = rng
    d = None; err = None
    for h in HOSTS:
        try:
            d = _http("https://%s/v8/finance/chart/%s?%s" % (h, urllib.parse.quote(ys), urllib.parse.urlencode(q))); break
        except Exception as e: err = e
    if d is None: raise err
    res = ((d.get("chart") or {}).get("result") or [None])[0]
    if not res: raise RuntimeError("yahoo: нет данных %s %s (%s)" % (ys, iv, (d.get("chart") or {}).get("error")))
    ts = res.get("timestamp") or []; qt = ((res.get("indicators") or {}).get("quote") or [{}])[0]
    O, H, L, C, V = (qt.get(k) or [] for k in ("open", "high", "low", "close", "volume"))
    per = {"1m": 60, "2m": 120, "5m": 300, "15m": 900, "30m": 1800, "60m": 3600, "1d": 86400}[iv]; out = []
    for i, t in enumerate(ts):
        try: o, h, l, c = O[i], H[i], L[i], C[i]
        except IndexError: break
        if o is None or h is None or l is None or c is None: continue
        v = (V[i] if i < len(V) else 0) or 0
        out.append([int(t) * 1000, float(o), float(h), float(l), float(c), float(v), int(t) * 1000 + per * 1000 - 1, 0, 0, 0, 0, 0])
    return out


def _agg(rows, tf):
    """Сборка из часовых: 2h/4h/6h с выравниванием по 00:00 UTC."""
    ms = IVSEC[tf] * 1000; out = []
    for r in rows:
        b = (r[0] // ms) * ms
        if out and out[-1][0] == b:
            o = out[-1]; o[2] = max(o[2], r[2]); o[3] = min(o[3], r[3]); o[4] = r[4]; o[5] += r[5]
        else: out.append([b, r[1], r[2], r[3], r[4], r[5], b + ms - 1, 0, 0, 0, 0, 0])
    return out


def _series(ys, tf):
    """Кэшированный ряд свечей (по возрастанию, с формирующейся), TTL по таймфрейму."""
    src = tf if tf in SRC else "1h"; iv, rng, ttl = SRC[src]; key = (ys, src)
    kl_ = _keylock.setdefault(key, threading.Lock())
    with kl_:
        c = _cache.get(key); now = time.time()
        if c and now - c[0] < (max(ttl, 1800) if _fs.closed_by_schedule(now) else ttl): rows = c[1]
        else:
            with _sem: rows = _yahoo(ys, iv, rng)
            rows.sort(key=lambda r: r[0]); dd = []
            for r in rows:
                if dd and dd[-1][0] == r[0]: dd[-1] = r
                else: dd.append(r)
            rows = dd; _cache[key] = (now, rows)
    return rows if src == tf else _agg(rows, tf)


def _kl_yahoo(sym, tf, limit=1000, start=None):
    """Как pos.kl (Binance): с start - первые limit свечей с openTime >= start; без start - последние limit."""
    if tf not in IVSEC: raise ValueError("interval %s" % tf)
    ys = ysym(sym); rows = _series(ys, tf); limit = int(limit)
    if start is not None:
        start = int(start); src = tf if tf in SRC else "1h"
        if rows and start < rows[0][0] and src in MAXWIN:      # начало раньше кэшированного ряда: прямой запрос окна
            iv = SRC[src][0]; now = time.time(); p1 = max(start / 1000.0, now - MAXWIN[src]); p2 = now + 60
            if iv == "1m": p2 = min(p2, p1 + MAXWIN["1m"])
            with _sem: deep = _yahoo(ys, iv, p1=p1, p2=p2)
            if src != tf: deep = _agg(deep, tf)
            have = {r[0] for r in deep}; rows = sorted(deep + [r for r in rows if r[0] not in have], key=lambda r: r[0])
        rows = [r for r in rows if r[0] >= start]; return rows[:limit]
    return rows[-limit:]


def price(sym):
    if MODE == "broker":
        q = _last(base(sym))
        if q and time.time() - q[0] < 180: return (q[1] + q[2]) / 2.0
    return float(kl(sym, "1m", 1)[-1][4])


_q = {}


def quote(sym, ttl=3.0):
    """Живая цена пары лёгким запросом (meta.regularMarketPrice, ~1 КБ), кэш ttl с. Для страницы; расчёты позиций идут по свечам."""
    if MODE == "broker":
        q = _last(base(sym))
        if q and time.time() - q[0] < 180: return (q[1] + q[2]) / 2.0
    ys = ysym(sym); now = time.time(); c = _q.get(ys)
    if c and now - c[0] < ttl: return c[1]
    with _sem:
        d = None
        for h in HOSTS:
            try: d = _http("https://%s/v8/finance/chart/%s?interval=1d&range=1d" % (h, urllib.parse.quote(ys))); break
            except Exception: continue
    if d is None: raise RuntimeError("yahoo quote %s" % ys)
    p = float((((d.get("chart") or {}).get("result") or [{}])[0].get("meta") or {})["regularMarketPrice"]); _q[ys] = (now, p); return p


def live_candle(sym):
    """(open, last) текущей 1m свечи пары или None."""
    try: k = kl(sym, "1m", 1)[-1]; return float(k[1]), float(k[4])
    except Exception: return None


def is_open(now=None):
    """Рынок форекса открыт: по времени (пт 22:00 - вс 22:00 UTC закрыт) и по свежести последней 1m свечи EURUSD (до 20 мин)."""
    t = time.gmtime(now or time.time()); wd = t.tm_wday; h = t.tm_hour + t.tm_min / 60.0
    if wd == 5 or (wd == 4 and h >= 22) or (wd == 6 and h < 22): return False
    if _fs.closed_by_schedule(now): return False    # WK1226: prazdniki iz holidays.json
    try: rows = kl("EURUSD", "1m", 40)
    except Exception: return False
    if not rows: return False
    tm = (now or time.time()) * 1000
    if tm - rows[-1][0] >= 20 * 60000: return False                 # последняя свеча старая: рынок стоит
    return any(9 * 60000 <= tm - r[0] <= 40 * 60000 for r in rows)  # после открытия прошло не меньше 9 минут: решения не по старым пятничным свечам


# ---------- свечи брокера (fx_quotes.py пишет 1m в quotes.db) ----------
_qc = {}; _offc = {}


def _qdb():
    con = sqlite3.connect("file:%s?mode=ro" % QDB, uri=True, timeout=10); return con


def _last(b):
    """(время, bid, ask) последней котировки брокера или None."""
    try:
        con = _qdb(); r = con.execute("SELECT t,bid,ask FROM last WHERE sym=?", (b,)).fetchone(); con.close(); return r
    except Exception: return None


def _bars1m(b):
    """1m свечи брокера пары (по возрастанию), кэш 2 с."""
    c = _qc.get(b); now = time.time()
    if c and now - c[0] < 2.0: return c[1]
    try:
        con = _qdb(); rows = con.execute("SELECT t,o,h,l,c FROM bars WHERE sym=? ORDER BY t", (b,)).fetchall(); con.close()
    except Exception: rows = []
    _qc[b] = (now, rows); return rows


def _offset(b, ybars):
    """Сдвиг истории Yahoo на уровень брокера: медиана (брокер - Yahoo) по общим минутам; считается один раз (>= 30 общих минут) и хранится в quotes.db (таблица off), чтобы все процессы видели одно значение."""
    if b in _offc: return _offc[b]
    try:
        con = _qdb(); r = con.execute("SELECT off FROM off WHERE sym=?", (b,)).fetchone(); con.close()
        if r: _offc[b] = float(r[0]); return _offc[b]
    except Exception: pass
    yd = {r[0] // 1000: r[4] for r in ybars}; d = sorted(bc - yd[t] for t, o, h, l, bc in _bars1m(b) if t in yd)
    if len(d) < 30: return 0.0
    off = d[len(d) // 2]
    try:
        con = sqlite3.connect(QDB, timeout=10); con.execute("CREATE TABLE IF NOT EXISTS off(sym TEXT PRIMARY KEY, off REAL, t INTEGER, n INTEGER)")
        con.execute("INSERT OR IGNORE INTO off VALUES(?,?,?,?)", (b, off, int(time.time()), len(d))); con.commit()
        off = float(con.execute("SELECT off FROM off WHERE sym=?", (b,)).fetchone()[0]); con.close()
    except Exception: pass
    _offc[b] = off; return off


def _mk(t, o, h, l, c, sec): return [t * 1000, o, h, l, c, 0.0, t * 1000 + sec * 1000 - 1, 0, 0, 0, 0, 0]


def _merge(sym, tf, yrows):
    """История Yahoo (сдвинутая) + свечи брокера, собранные из 1m. Для минут без данных брокера остаётся Yahoo."""
    b = base(sym); q = _bars1m(b)
    if not q or tf == "1d": return yrows
    sec = IVSEC[tf]; y1 = _kl_yahoo(sym, "1m", 100000); off = _offset(b, y1)
    first = -(-q[0][0] // sec) * sec                                    # первая граница таймфрейма не раньше начала записи
    out = [[r[0], r[1] + off, r[2] + off, r[3] + off, r[4] + off, r[5], r[6], 0, 0, 0, 0, 0] for r in yrows if r[0] // 1000 < first]
    bk = {}
    for t, o, h, l, c in q:
        if t < first: continue
        k = t // sec * sec; x = bk.get(k)
        if x is None: bk[k] = [t, o, h, l, c]
        else: x[2] = max(x[2], h); x[3] = min(x[3], l); x[4] = c
    ys = {r[0] // 1000: r for r in yrows}
    for k in sorted(set(bk) | {t for t in ys if t >= first}):
        if k in bk: x = bk[k]; out.append(_mk(k, x[1], x[2], x[3], x[4], sec))
        else: r = ys[k]; out.append([r[0], r[1] + off, r[2] + off, r[3] + off, r[4] + off, r[5], r[6], 0, 0, 0, 0, 0])
    return out


def kl(sym, tf, limit=1000, start=None):
    """Как pos.kl (Binance). Режим broker: история Yahoo + свечи брокера, иначе чистый Yahoo."""
    if MODE != "broker": return _kl_yahoo(sym, tf, limit, start)
    y = _kl_yahoo(sym, tf, 100000, None if start is None else start)
    try: rows = _merge(sym, tf, y)
    except Exception: rows = y
    if start is not None: return [r for r in rows if r[0] >= int(start)][:int(limit)]
    return rows[-int(limit):]


if __name__ == "__main__":
    import sys
    s = sys.argv[1] if len(sys.argv) > 1 else "EURUSD"; tf = sys.argv[2] if len(sys.argv) > 2 else "5m"
    r = kl(s + "USDT", tf, 5); print(len(kl(s + "USDT", tf, 1000)), "bars; last 5:", r)
