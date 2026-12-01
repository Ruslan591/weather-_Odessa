# -*- coding: utf-8 -*-
"""tg_chron.py -- хроника позиций и условных позиций (теней линии ④) в Telegram (сервис tg-chron).

Что делает: раз в 10 с смотрит positions.json (позиции счёта «Регрессия»), shadow.json и live/data/bal_lines.json (кого берёт линия ④ баланса, ставка и риск каждой сделки).
По каждой открытой/закрытой сделке ведёт ОДНО сообщение в канале TG_CHAT_LIVE («Счёт и позиции»): вход, БУ, каждое подтягивание стопа, пик, касание стопа и выход, время до секунд (киевское),
ставка и риск в шапке. Сообщение правится на месте. При закрытии в канал TG_CHAT_REVIEWS («Разборы и обучение») уходит итоговый протокол (то же + сравнение «бумага / лента сделок Binance»).
Ход тени восстанавливается повтором pos.step по минутным свечам (на S733 совпал с записью до знака), секунды берутся из aggTrades; метки времени бота (когда бот увидел свечу и применил стоп) пишет tl_log.
Только исходящие запросы (Telegram, data-api.binance.vision). Ничего не пишет в позиции, ордера и режимы. Режим проверки: python tg_chron.py dry <ключ S<id> | P<id>>."""
import copy, html, json, os, sys, time, traceback, urllib.error, urllib.parse, urllib.request
from datetime import datetime
sys.path.insert(0, "/opt/trading-bot/positions")
D = os.environ.get("POS_DIR", "/opt/trading-bot/positions_regr"); os.environ["POS_DIR"] = D
import pos
try: pos.decisions.auto = lambda *a, **k: None      # повтор по свечам не пишет в журнал решений
except Exception: pass
try: import tl_log
except Exception: tl_log = None
STEP = getattr(pos, "_step_raw", pos.step)
ENVF = "/opt/trading-bot/tg.env"; BALF = "/opt/trading-bot/live/data/bal_lines.json"
POSF = os.path.join(D, "positions.json"); SHF = os.path.join(D, "shadow.json"); STF = os.path.join(D, "tg_chron.json")
try:
    from zoneinfo import ZoneInfo; KY = ZoneInfo("Europe/Kyiv")
except Exception:
    from datetime import timezone, timedelta; KY = timezone(timedelta(hours=2))
KIND_RU = {"bounce": "отбой", "break": "пробой"}
REASON_RU = {"stop": "стоп", "trail/BE": "трейлинг / безубыток", "target": "цель", "time": "по времени", "manual": "вручную", "liquidation": "ликвидация"}
RESET = ("exit", "t_out", "reason", "net_pct", "r_mult", "pnl_usd", "parts", "rem", "tp1_done", "tp1_t", "be2_done", "be2_t", "armed_t", "trail_t", "sr_t", "mfe_pct", "mae_pct", "tl")


def log(m): print(time.strftime("%H:%M:%S"), m, flush=True)


def jload(path, default=None):
    for _ in range(3):
        try: return json.load(open(path, encoding="utf-8"))
        except Exception: time.sleep(0.2)
    return default


def env():
    e = {}
    for ln in open(ENVF, encoding="utf-8"):
        if "=" in ln: k, v = ln.strip().split("=", 1); e[k] = v
    return e


def fp(x):
    x = float(x)
    if x >= 1000: return "%.1f" % x
    if x >= 100: return "%.2f" % x
    if x >= 10: return "%.3f" % x
    if x >= 1: return "%.4f" % x
    if x >= 0.01: return "%.6f" % x
    return "%.8f" % x


def tt(ms, frac=False):
    d = datetime.fromtimestamp(ms / 1000.0, KY); s = d.strftime("%H:%M:%S")
    return s + (".%d" % (int(ms % 1000) // 100)) if frac else s


def dd(ms): return datetime.fromtimestamp(ms / 1000.0, KY).strftime("%d.%m")


def sg(x, nd=2, unit=""): return ("%+." + str(nd) + "f%s") % (x, unit)


def symu(s):
    s = str(s).upper(); return s if s.endswith("USDT") else s + "USDT"


# ---------------- Binance: свечи 1m и тики ----------------
def fetch_trades(sym, a, b):
    out = []; cur = int(a)
    while cur < b and len(out) < 30000:
        u = "https://data-api.binance.vision/api/v3/aggTrades?symbol=%s&startTime=%d&endTime=%d&limit=1000" % (symu(sym), cur, b)
        r = json.load(urllib.request.urlopen(u, timeout=25))
        if not r: break
        out += r
        if len(r) < 1000: break
        cur = r[-1]["T"] + 1
    return out


def replay(src):
    """Повтор хода сделки pos.step по закрытым свечам 1m с момента входа. Возвращает события (t = закрытие свечи), пик, последнюю свечу и признак совпадения с записью."""
    p = copy.deepcopy(src)
    for k in RESET: p.pop(k, None)
    p.update(status="open", stop=p["stop0"], armed=False, trail_act=False, hi=p["entry"], lo=p["entry"], last_t=(p["t_in"] // 60000) * 60000)
    side = 1 if p["side"] == "long" else -1; closed = src.get("status") == "closed" and src.get("t_out")
    ev = []; peak = None; lastc = None; n = 0; start = p["last_t"] + 60000; now = int(time.time() * 1000)
    for _ in range(4):
        ks = pos.kl(src["sym"], "1m", 1000, start)
        ks = [k for k in ks if int(k[0]) + 60000 <= now]
        if not ks: break
        done = False
        for k in ks:
            if closed and int(k[0]) >= src["t_out"]: done = True; break
            b = tl_log.snap(p); STEP(p, k); p["last_t"] = int(k[0]); n += 1
            for kind, old, new in tl_log.events(p, b): ev.append({"t": int(k[0]) + 60000, "k": kind, "old": old, "new": new, "hi": float(k[2]), "lo": float(k[3]), "c": float(k[4]), "ts": None})
            ext = float(k[2]) if side > 0 else float(k[3])
            if peak is None or (side > 0 and ext > peak[1]) or (side < 0 and ext < peak[1]): peak = (int(k[0]), ext)
            lastc = (int(k[0]), float(k[4]))
            if p["status"] != "open": done = True; break
        if done or len(ks) < 900: break
        start = int(ks[-1][0]) + 60000
    ok = None
    if closed: ok = abs((p.get("exit") or 0) - src["exit"]) < 1e-9 * max(1, abs(src["exit"])) and p.get("t_out") == src["t_out"]
    return {"ev": ev, "peak": peak, "last": lastc, "ok": ok, "n": n, "stop": p.get("stop")}


def events_pos(p):
    """События позиции счёта: p["tl"] (с метками бота), для старых позиций из полей armed_t, trail_t, tp1_t, t_out."""
    if p.get("tl"): return {"ev": [dict(e) for e in p["tl"]], "peak": None, "last": None, "ok": True, "n": 0, "stop": p.get("stop")}
    ev = []
    if p.get("armed_t"): ev.append({"t": p["armed_t"], "k": "be", "old": p.get("stop0"), "new": p.get("lock_px"), "ts": None})
    if p.get("tp1_t"): ev.append({"t": p["tp1_t"], "k": "tp1", "old": 1.0, "new": p.get("rem"), "ts": None})
    if p.get("trail_t") and p.get("trail_t") != p.get("armed_t"): ev.append({"t": p["trail_t"], "k": "trail_start", "old": None, "new": None, "ts": None})
    if p.get("status") == "closed" and p.get("t_out"): ev.append({"t": p["t_out"], "k": "close", "old": p.get("exit"), "new": p.get("reason"), "ts": None})
    return {"ev": sorted(ev, key=lambda e: e["t"]), "peak": None, "last": None, "ok": None, "n": 0, "stop": p.get("stop")}


# ---------------- секунды по тикам ----------------
def ticks_tasks(it, rp):
    src = it["src"]; side = 1 if src["side"] == "long" else -1; T = []
    T.append(("entry", src["t_in"] - 500, src["t_in"] + 30000, "first_after", src["t_in"]))
    seen_be = False
    for e in rp["ev"]:
        if e["k"] == "be" and not seen_be and src.get("be_px"): seen_be = True; T.append(("be@%d" % e["t"], e["t"] - 60000, e["t"] + 200, "cross_up", src["be_px"]))
        elif e["k"] in ("stop", "trail_start", "be", "be2") and e.get("new") is not None: T.append(("stop@%d" % e["t"], e["t"] - 60000, e["t"], "extreme", None))
        elif e["k"] == "close":
            r = src.get("reason")
            if r in ("stop", "trail/BE"): T.append(("close", e["t"] - 60000, e["t"] + 3500, "touch_stop", src.get("stop")))
            elif r == "target": T.append(("close", e["t"] - 60000, e["t"] + 500, "cross_up", src.get("tp")))
    if rp.get("peak"): T.append(("peak", rp["peak"][0], rp["peak"][0] + 60000, "extreme", None))
    return T


def run_task(it, kind, a, b, arg, tr):
    src = it["src"]; side = 1 if src["side"] == "long" else -1
    if kind == "first_after":
        x = next((x for x in tr if x["T"] >= arg), None); return {"t": x["T"], "p": float(x["p"])} if x else None
    if kind == "cross_up":      # цена дошла до уровня в сторону сделки (long: >=, short: <=)
        x = next((x for x in tr if x["T"] >= a and ((side > 0 and float(x["p"]) >= arg) or (side < 0 and float(x["p"]) <= arg))), None); return {"t": x["T"], "p": float(x["p"])} if x else None
    if kind == "extreme":
        w = [x for x in tr if a <= x["T"] < b]
        if not w: return None
        x = max(w, key=lambda y: float(y["p"])) if side > 0 else min(w, key=lambda y: float(y["p"])); return {"t": x["T"], "p": float(x["p"])}
    if kind == "touch_stop":    # первый тик против сделки через стоп (long: <=, short: >=) и худший тик за 3 с после касания
        w = [x for x in tr if a <= x["T"] <= b - 3500 + 1000]
        x = next((x for x in w if (side > 0 and float(x["p"]) <= arg) or (side < 0 and float(x["p"]) >= arg)), None)
        if not x: return None
        ww = [float(y["p"]) for y in tr if x["T"] <= y["T"] <= x["T"] + 3000]
        return {"t": x["T"], "p": float(x["p"]), "w": (min(ww) if side > 0 else max(ww)), "wn": len(ww)}
    return None


def resolve_ticks(it, rp, tk, budget):
    n = 0; att = tk.setdefault("_a", {})
    for name, a, b, kind, arg in ticks_tasks(it, rp):
        if name in tk or att.get(name, 0) >= 4: continue
        if n >= budget: break
        n += 1
        try:
            tr = fetch_trades(it["src"]["sym"], a, b); r = run_task(it, kind, a, b, arg, tr)
            if r is not None: tk[name] = r
            else: att[name] = att.get(name, 0) + 1
        except Exception as ex:
            att[name] = att.get(name, 0) + 1; log("ticks %s %s: %s" % (it["key"], name, str(ex)[:100]))
    return n


def pending(it, rp, tk):
    att = tk.get("_a", {})
    return [name for name, a, b, kind, arg in ticks_tasks(it, rp) if name not in tk and att.get(name, 0) < 4]


# ---------------- текст ----------------
def render(it, rp, tk, protocol=False):
    src = it["src"]; sh = it["kind"] == "S"; side = 1 if src["side"] == "long" else -1; entry = src["entry"]; Rp = src.get("R_pct") or 0
    closed = src.get("status") == "closed" and src.get("t_out"); sym = str(src["sym"]).replace("USDT", ""); lev = src.get("lev", 5) or 5
    def rr(price): return ((price / entry - 1) * 100 * side) / Rp if Rp else 0.0
    def pc(price): return (price / entry - 1) * 100 * side
    L = []; row = it.get("row")
    if closed:
        net = src.get("net_pct") or 0; icon = "✅" if net > 0 else ("❌" if net < 0 else "⚪")
    else: icon = "🟢"
    num = ("👻 %s (S%s)" % (it["x"].get("sn") or it["x"].get("id"), it["x"].get("id"))) if sh else "#%s" % src["id"]
    L.append("%s %s · %s %s%s%s" % (icon, num, sym, src["side"].upper(), (" · " + str(it["x"].get("tf")) + " " + KIND_RU.get(it["x"].get("kind"), str(it["x"].get("kind") or ""))) if sh else "", " · идёт" if not closed else ""))
    if sh: L.append("Тень%s · линия ④ баланса" % (" «без фильтра»" if it.get("cf") else ""))
    else: L.append("Позиция счёта «Регрессия»")
    if sh and row and len(row) > 11 and row[11]:
        n = float(row[11]); rk = row[12] if len(row) > 12 and row[12] is not None else None
        L.append("Ставка %.1f $ (маржа %.2f $ ×%d)%s" % (n, n / lev, lev, (" · риск по стопу %.2f%% баланса" % rk) if rk is not None else ""))
    elif not sh:
        stake = float(src.get("stake") or 0); L.append("Ставка %.2f $ (маржа %.2f $ ×%d) · риск по стопу ≈ %.2f $" % (stake, stake / lev, lev, stake * (Rp + 0.12) / 100))
    L.append("")
    lines = []           # (время мс для порядка, [строки])
    e0 = ["Вход %s%s" % (fp(entry), " (цена сигнала)" if sh else ""), "стоп %s (1R = %.2f%%) · цель %s" % (fp(src.get("stop0") or src["stop"]), Rp, fp(src["tp"]) if src.get("tp") else "—")]
    t_en = src["t_in"]; k = tk.get("entry")
    if k: e0.append("рынок: %s по %s (%s %.2f%%)" % (tt(k["t"], True), fp(k["p"]), "лучше" if (entry - k["p"]) * side > 0 else "хуже", abs((k["p"] / entry - 1) * 100)))
    lines.append((t_en, tt(t_en, True), e0))
    first_be = True
    for e in rp["ev"]:
        t = e["t"]; bot = (" · бот +%.1f с" % ((e["ts"] - t) / 1000.0)) if (e.get("ts") and 0 <= e["ts"] - t < 120000) else ""
        if e["k"] == "be":
            kb = tk.get("be@%d" % t)
            if kb: lines.append((kb["t"], tt(kb["t"], True), ["Цена дошла до БУ %s (%s R)" % (fp(src["be_px"]), "+%.1f" % rr(src["be_px"])), "тик %s" % fp(kb["p"])]))
            lines.append((t, tt(t), ["БУ: стоп %s → %s%s" % (fp(e["old"]) if e.get("old") else "—", fp(e["new"]) if e.get("new") else "—", bot)])); first_be = False
        elif e["k"] == "trail_start": lines.append((t, tt(t), ["Трейл включён%s" % bot]))
        elif e["k"] == "tp1": lines.append((t, tt(t), ["Частичная цель: осталось %.0f%%%s" % (100 * (e.get("new") or 0), bot)]))
        elif e["k"] == "be2": lines.append((t, tt(t), ["Второй БУ: стоп → %s%s" % (fp(e["new"]) if e.get("new") else "—", bot)]))
        elif e["k"] == "stop":
            ks = tk.get("stop@%d" % t); extra = (" ← экстремум %s в %s" % (fp(ks["p"]), tt(ks["t"], True))) if ks else ""
            lines.append((t, tt(t), ["стоп → %s%s%s" % (fp(e["new"]), bot, extra)]))
        elif e["k"] == "close":
            kc = tk.get("close"); reason = src.get("reason")
            if reason in ("stop", "trail/BE") and kc: lines.append((kc["t"], tt(kc["t"], True), ["Касание стопа %s, тик %s" % (fp(src.get("stop")), fp(kc["p"]))]))
    pk = tk.get("peak")
    if pk and rp.get("peak"): lines.append((pk["t"], tt(pk["t"], True), ["Пик %s (%s, %s R)" % (fp(pk["p"]), sg(pc(pk["p"]), 1, "%"), sg(rr(pk["p"]), 2))]))
    if closed:
        t = src["t_out"]; kc = tk.get("close")
        lines.append((t + 1 if kc is None else kc["t"] + 1, tt(kc["t"], True) if kc else tt(t), ["Выход %s · %s · %s R · %s" % (fp(src["exit"]), sg(src.get("net_pct") or 0, 2, "%"), sg(src.get("r_mult") or 0, 2), REASON_RU.get(src.get("reason"), src.get("reason") or ""))]))
    lines.sort(key=lambda z: z[0]); lastd = None
    for t, ts_, ls in lines:
        d = dd(t)
        if d != lastd: L.append(d); lastd = d
        pad = "\u2003\u2003"      # обычный (не моноширинный) шрифт: без выравнивания пробелами
        for i, s in enumerate(ls): L.append((ts_ + "  " + s) if i == 0 else (pad + s))
    L.append("")
    if closed:
        mins = int((src["t_out"] - src["t_in"]) / 60000); dur = ("%d ч %d мин" % (mins // 60, mins % 60)) if mins >= 60 else "%d мин" % mins
        s = "Итог: %s · %s R · %s в сделке" % (sg(src.get("net_pct") or 0, 2, "%"), sg(src.get("r_mult") or 0, 2), dur)
        if pk: s += " · с пика отдано %.2f R" % (rr(pk["p"]) - (src.get("r_mult") or 0))
        L.append(s)
        kc = tk.get("close")
        if kc and kc.get("w") is not None and src.get("reason") in ("stop", "trail/BE"):
            w = kc["w"]; net_w = pc(w) - 0.07
            L.append("Реальный стоп-маркет: худший тик за 3 с после касания %s (%s R) %s" % (fp(w), sg(net_w / Rp if Rp else 0, 2), "= бумага" if abs(w - src["exit"]) <= 0.0003 * w else "(бумага %s)" % fp(src["exit"])))
        if protocol:
            ke = tk.get("entry")
            if ke: L.append("Вход: бумага %s, первая сделка рынка %s (рынок %s на %.2f%%)" % (fp(entry), fp(ke["p"]), "лучше" if (entry - ke["p"]) * side > 0 else "хуже", abs((ke["p"] / entry - 1) * 100)))
            if rp.get("ok") is False: L.append("⚠ повтор по свечам не совпал с записью, ход приблизительный")
    else:
        lc = rp.get("last"); st = rp.get("stop") or src.get("stop")
        if lc: L.append("Идёт · свеча %s закрыта по %s (%s, %s R) · стоп %s" % (tt(lc[0] + 60000), fp(lc[1]), sg(pc(lc[1]), 2, "%"), sg(rr(lc[1]), 2), fp(st)))
        else: L.append("Идёт · стоп %s" % fp(st))
    return "\n".join(L)


# ---------------- Telegram ----------------
class TG:
    def __init__(self):
        e = env(); self.tok = e["TG_TOKEN"]; self.live = e.get("TG_CHAT_LIVE"); self.rev = e.get("TG_CHAT_REVIEWS") or e.get("TG_CHAT_ID")

    def call(self, method, fields):
        data = urllib.parse.urlencode(fields).encode()
        try: return True, json.load(urllib.request.urlopen(urllib.request.Request("https://api.telegram.org/bot%s/%s" % (self.tok, method), data=data), timeout=20))
        except urllib.error.HTTPError as e:
            try: j = json.loads(e.read().decode("utf-8", "replace"))
            except Exception: j = {}
            desc = str(j.get("description", e)); ra = (j.get("parameters") or {}).get("retry_after")
            if "not modified" in desc: return True, {}
            if ra: return "wait", int(ra)
            if "not found" in desc or "MESSAGE_ID_INVALID" in desc or "can't be edited" in desc: return "gone", desc
            return False, desc
        except Exception as e: return False, str(e)

    def put(self, chat, text, mid=None):
        h = html.escape(text, quote=False)[:3900]      # обычный текст (крупнее, чем в <pre>); первая строка жирная
        f = {"chat_id": chat, "text": "<b>%s</b>" % h.split("\n", 1)[0] + (("\n" + h.split("\n", 1)[1]) if "\n" in h else ""), "parse_mode": "HTML", "disable_notification": "true"}
        if mid: f["message_id"] = mid; return self.call("editMessageText", f)
        return self.call("sendMessage", f)


# ---------------- сбор и главный цикл ----------------
def collect(extra_keys=()):
    items = []; bal = jload(BALF, {}) or {}; l2 = ((bal.get("lines") or {}).get("l2") or {})
    rows = {str(x[0]): x for x in (l2.get("tl") or [])}
    sh = {str(x.get("id")): x for x in ((jload(SHF, {}) or {}).get("items") or [])}
    for iid, x in sh.items():
        key = "S" + iid
        if iid not in rows and key not in extra_keys: continue
        if x.get("var") not in ("A", None): continue
        st = x.get("status"); p = x.get("p") or {}; cf = x.get("cf") or {}
        if st in ("closed", "open") and p.get("t_in"): src, cfl = p, False
        elif st == "filtered" and cf.get("t_in"): src, cfl = cf, True
        else: continue
        items.append({"key": key, "kind": "S", "src": src, "x": x, "cf": cfl, "row": rows.get(iid)})
    now = int(time.time() * 1000)
    for p in jload(POSF, []) or []:
        key = "P%s" % p.get("id")
        if p.get("status") == "open" or key in extra_keys or (p.get("t_out") and now - p["t_out"] < 6 * 3600000): items.append({"key": key, "kind": "P", "src": p, "x": {}, "cf": False, "row": None})
    return items


def build(it, cache):
    src = it["src"]; key = it["key"]; ck = (src.get("last_t"), src.get("status"), src.get("t_out"))
    c = cache.get(key)
    if c and c[0] == ck: return c[1]
    rp = replay(src) if it["kind"] == "S" else events_pos(src)
    cache[key] = (ck, rp); return rp


def save(st):
    tmp = STF + ".tmp"; json.dump(st, open(tmp, "w"), ensure_ascii=False); os.replace(tmp, STF)


def loop():
    g = TG()
    if not g.live: log("TG_CHAT_LIVE не задан: хроника выключена"); return
    log("tg_chron: старт, хроника в %s, протоколы в %s" % (g.live, g.rev))
    st = jload(STF, None); first = st is None; st = st or {"posts": {}}; cache = {}; wait_until = 0.0
    while True:
        try:
            time.sleep(10); now = time.time()
            if now < wait_until: continue
            items = collect()
            if first:
                for it in items:
                    if it["src"].get("status") == "closed": st["posts"][it["key"]] = {"skip": True}
                first = False; save(st)
            did = 0
            for it in items:
                if did >= 2: break
                key = it["key"]; rec = st["posts"].setdefault(key, {})
                if rec.get("skip") or rec.get("done"): continue
                src = it["src"]; closed = bool(src.get("status") == "closed" and src.get("t_out"))
                if not closed: rec["seen_open"] = True
                elif not rec.get("mid") and not rec.get("seen_open") and int(now * 1000) - src["t_out"] > 6 * 3600000: rec["skip"] = True; continue
                rp = build(it, cache); tk = rec.setdefault("tk", {})
                resolve_ticks(it, rp, tk, 3)
                pend = pending(it, rp, tk)
                if closed and pend and now - rec.get("closed_seen", now) < 600: rec.setdefault("closed_seen", now); save(st); continue
                sig = [closed, len(rp["ev"]), len(tk) - 1, rp.get("stop")]
                if rec.get("mid") and rec.get("sig") == sig and (closed or now - rec.get("t", 0) < 300): continue
                text = render(it, rp, tk)
                r = g.put(g.live, text, rec.get("mid"))
                if r[0] is True:
                    if not rec.get("mid"): rec["mid"] = r[1]["result"]["message_id"]
                    rec["sig"] = sig; rec["t"] = now; did += 1
                    if closed and not rec.get("rev") and g.rev:
                        r2 = g.put(g.rev, "ПРОТОКОЛ СДЕЛКИ\n" + render(it, rp, tk, protocol=True))
                        if r2[0] is True: rec["rev"] = r2[1]["result"]["message_id"]
                        elif r2[0] == "wait": wait_until = time.time() + r2[1] + 1
                    if closed and (rec.get("rev") or not g.rev): rec["done"] = True
                    save(st)
                elif r[0] == "wait": wait_until = time.time() + r[1] + 1; log("лимит Telegram, пауза %d с" % (r[1] + 1)); break
                elif r[0] == "gone": log("%s: сообщение недоступно, пересоздаю" % key); rec.pop("mid", None); save(st)
                else: log("ошибка Telegram %s: %s" % (key, str(r[1])[:160])); wait_until = time.time() + 30; break
        except Exception: log("loop error: " + traceback.format_exc()[-600:]); time.sleep(10)


def dry(key):
    its = [i for i in collect(extra_keys=(key,)) if i["key"] == key]
    if not its: print("нет сделки", key); return
    it = its[0]; rp = build(it, {}); tk = {}
    for _ in range(6):
        if not resolve_ticks(it, rp, tk, 20): break
    print("replay ok=%s events=%d candles=%d ticks=%d pending=%s" % (rp["ok"], len(rp["ev"]), rp["n"], len(tk) - 1, pending(it, rp, tk)))
    print("-----"); print(render(it, rp, tk)); print("-----"); print(render(it, rp, tk, protocol=True))


if __name__ == "__main__":
    if len(sys.argv) > 2 and sys.argv[1] == "dry": dry(sys.argv[2])
    else: loop()
