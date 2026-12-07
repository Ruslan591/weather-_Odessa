# -*- coding: utf-8 -*-
"""tg_bot.py -- Telegram-бот счёта «Регрессия» (сервис tg-bot-regr). Окружение: /opt/tg-notify/venv (matplotlib), POS_DIR=/opt/trading-bot/positions_regr.

Только исходящие запросы к api.telegram.org (long polling), входящих портов нет. Принимает команды ТОЛЬКО от TG_USER_ID.
Связь с торговой логикой через файлы (см. tg_gate.py): читает tg_outbox.jsonl (события), пишет tg_inbox.jsonl (нажатия). В orders.json и tg_mode.json НЕ пишет.
Меню: /mode (сон / монитор / авто, для монитора таймер 1/2/4/8 ч или без), /status. Под предложением: «Поставить» / «Отклонить» (с причиной); под ордером в авто: «Отменить ордер»."""
import json, os, sys, time, threading, traceback
from datetime import datetime
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import tg_notify as T
try: import tg_express as X        # мнение бота в экспрессе; удалить файл -> работает без него
except Exception: X = None
try: import tg_post as PST        # компактная подпись поста экспресса: вердикт, затем параметры ✓/✗; удалить файл или tg_post.json {"enabled": false} -> прежний длинный пост
except Exception: PST = None
try: import tg_htf as HT          # свечи H1/H4 (цвет, тело от среднего, фаза) - строка в постах без мнения; удалить файл -> без строки
except Exception: HT = None
try: import tg_fit as FIT         # вписывание подписи поста в лимит Telegram (1024) без обрезки на середине строки; удалить файл -> старая обрезка по длине
except Exception: FIT = None
try: import tg_target as TGT      # самообучение цели (Авто и экспресс); см. tg_target.py
except Exception: TGT = None
try: import tg_regime as RG        # режим рынка (падающий/растущий/флэт): пока только показ и запись; удалить файл -> без режима
except Exception: RG = None
try: import tg_btc1m as B1       # данные BTC 1m и вердикт в постах слежения; удалить файл -> без строки
except Exception: B1 = None
try: import tg_review as RV        # разбор закрытых сделок и коррекции порогов; удалить файл -> без самообучения
except Exception: RV = None
try: import tg_learn as LRN        # журнал «согласен / не согласен»; можно отключить кнопкой или удалить файл
except Exception: LRN = None
try: import tg_shadow as SH        # теневые бумажные позиции по пропущенным сигналам «ЗАХОДИТЬ» (на счёт не влияют); удалить файл -> без них
except Exception: SH = None

D = os.environ.get("POS_DIR", "/opt/trading-bot/positions_regr")
ACCT = os.environ.get("TG_ACCT_NAME", "Регрессия")
OUTF = os.path.join(D, "tg_outbox.jsonl"); OUTOFF = os.path.join(D, "tg_out.off"); INF = os.path.join(D, "tg_inbox.jsonl")
WATCHF = os.path.join(D, "tg_watch.json"); MODEF = os.path.join(D, "tg_mode.json"); MSGF = os.path.join(D, "tg_msgs.json"); ORDF = os.path.join(D, "orders.json"); POSF = os.path.join(D, "positions.json")
ENV = T._env(); ADMIN = int(ENV["TG_USER_ID"]); CHAT = str(ENV["TG_CHAT_ID"])
RVCHAT = str(ENV.get("TG_CHAT_REVIEWS") or CHAT)      # разборы сделок идут в канал «Разборы и обучение», если задан
MODE_RU = {"sleep": "😴 Сон", "monitor": "👁 Монитор", "auto": "🤖 Авто"}
REASONS = [("против импульса", "impulse"), ("пробой границы", "brk"), ("флет", "flat"), ("слабый объём", "vol"), ("уровень не тот", "level"), ("цена не дошла до уровня", "far"), ("поздно: точка пройдена", "passed"), ("не в ту сторону", "wrongdir"), ("другое (написать)", "other"), ("без причины", "none")]
REASON_RU = {c: t for t, c in REASONS}; REASON_RU.update({"late": "далеко/поздно (старый код)", "other": "другое"})
pending_text = {}   # oid ордера, по которому ждём текст причины («другое»)
lock = threading.Lock()


def log(m): print(time.strftime("%H:%M:%S"), m, flush=True)


def api(method, **kw):
    return T._post(method, {k: (json.dumps(v, ensure_ascii=False) if isinstance(v, (dict, list)) else v) for k, v in kw.items()})


def hhmm(ms): return datetime.fromtimestamp(ms / 1000, T._tz()).strftime("%H:%M")
def hms(ms): return datetime.fromtimestamp(ms / 1000, T._tz()).strftime("%H:%M:%S")      # время с секундами (контроль входа)


def jload(path, default):
    for _ in range(3):
        try: return json.load(open(path, encoding="utf-8"))
        except Exception: time.sleep(0.2)
    return default


def msgs_load(): return jload(MSGF, {})


def msgs_save(m):
    tmp = MSGF + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f: json.dump(m, f, ensure_ascii=False)
    os.replace(tmp, MSGF)


def inbox(ev):
    ev = dict(ev); ev["ts"] = int(time.time() * 1000)
    with lock, open(INF, "a", encoding="utf-8") as f: f.write(json.dumps(ev, ensure_ascii=False, separators=(",", ":")) + "\n")


def load_order(oid):
    for o in jload(ORDF, []):
        if o.get("id") == oid: return o
    return None


def mode_state(): return jload(MODEF, {"mode": "auto", "missed": 0, "max_missed": 3, "until": None})


def mode_text():
    m = mode_state(); s = "Режим счёта «%s»: %s" % (ACCT, MODE_RU.get(m["mode"], m["mode"]))
    if m["mode"] == "monitor":
        s += "\n⏱ Таймфрейм сканера: %s (кнопка «Таймфрейм»)" % TFRU.get(m.get("tf"), "5м")
        s += "\nПропущено подряд: %d из %d" % (m.get("missed", 0), m.get("max_missed", 3))
        if m.get("until"): s += "\nТаймер до %s%s" % (hhmm(m["until"]), " (в экспрессе не действует)" if m.get("express") else "")
        if m.get("express"): s += "\n⚡ Экспресс слежение ВКЛ: счётчик пропусков и таймер не действуют, анализ с мнением бота приходит после каждой закрытой свечи, пока не выключите." + ("\n🧠 Обучение (запись ваших ответов): %s" % ("вкл" if LRN and LRN.enabled() else "выкл") if LRN else "")
        if m.get("express") and m.get("autoorder"): s += "\n🤖 Автоордер ВКЛ: когда в посте мнение бота «можно заходить» (отбой от линии или пробой), бот сам ставит ордер по рынку, параллельно с постами. Ордер можно отменить в /orders."
        if m.get("alerts_off"): s += "\n🔕 Новые алерты отключены (идущие слежения продолжаются). Таймер идёт."
    s += {"sleep": "\nНовых ордеров нет, уведомлений о новых точках нет. Открытые позиции продолжает вести бот; неподтверждённые вами ордера отменены.",
          "monitor": "\nБот присылает момент, когда цена касается или пересекает линию канала. Вы решаете: «Отклонить» или «Следить», а при слежении после каждой свечи можно выставить ордер. Одновременно не больше трёх графиков в работе.",
          "auto": "\nБот ставит ордера сам и присылает график."}.get(m["mode"], "")
    return s


TFRU = {"5m": "5м", "15m": "15м", "1h": "1ч", "4h": "4ч", "1d": "1д"}     # таймфреймы сканера слежения (tg_gate.TFS)


def cur_tf():
    t = mode_state().get("tf")
    return t if t in TFRU else "5m"


def klf(sym, tf=None):
    """Файл свечей пары в общем кэше chan_orders для таймфрейма tf (по умолчанию 5m)."""
    return "/tmp/klcache/%s_%s_1000.json" % (sym, tf if tf in TFRU else "5m")


def lok(v=None):
    """Обучение (кнопки «Согласен», «Здесь надо было заходить», запись ответов) ведётся только по 5m: исходы считаются по свечам 5m."""
    return bool(LRN and LRN.enabled() and ((v or {}).get("tf") or "5m") == "5m")


def tf_picker():
    cur = cur_tf()
    kb = [[{"text": ("✅ " if k == cur else "") + TFRU[k], "callback_data": "tf:" + k} for k in ("5m", "15m", "1h", "4h", "1d")]]
    api("sendMessage", chat_id=CHAT, text="⏱ Таймфрейм сканера отбоя и пробоя (сейчас %s).\nПосле переключения алерты и слежения прежнего таймфрейма снимаются, каналы и сигналы считаются по свечам выбранного таймфрейма. Авто, ордера по правилам Авто и сопровождение позиций остаются на 5м." % TFRU[cur], reply_markup={"inline_keyboard": kb})


MENU = [[{"text": "😴 Сон", "callback_data": "m:sleep"}, {"text": "👁 Монитор", "callback_data": "m:monitor"}, {"text": "🤖 Авто", "callback_data": "m:auto"}], [{"text": "💼 Счёт и позиции", "callback_data": "st"}, {"text": "📋 Ордера", "callback_data": "ol"}]]
REFRESH = [[{"text": "🔄 Обновить", "callback_data": "st"}]]


def menu(off=None):
    """Главное меню; в Мониторе добавляется кнопка отключения / включения алертов (off - явное состояние из события)."""
    m = mode_state()
    if m.get("mode") != "monitor": return MENU
    if off is None: off = bool(m.get("alerts_off"))
    rows = MENU + [[{"text": "🔔 Включить алерты" if off else "🔕 Отключить алерты", "callback_data": "al:1" if off else "al:0"}]]
    ex = bool(m.get("express"))
    rows.append([{"text": "👁 Слежений одновременно: %d (изменить)" % int(m.get("max_watch", 8)), "callback_data": "mw"}])
    rows.append([{"text": "⏱ Таймфрейм: %s (изменить)" % TFRU.get(m.get("tf"), "5м"), "callback_data": "tf"}])
    rows.append([{"text": "⚡ Выключить экспресс" if ex else "⚡ Экспресс слежение", "callback_data": "ex:0" if ex else "ex:1"}])
    if ex:
        ao = bool(m.get("autoorder"))
        rows.append([{"text": "🤖 Автоордер: ВКЛ (нажмите, чтобы выключить)" if ao else "🤖 Автоордер: выкл (нажмите, чтобы включить)", "callback_data": "ao:0" if ao else "ao:1"}])
    if ex and LRN: rows.append([{"text": "🧠 Обучение: %s (нажмите, чтобы %s)" % (("вкл", "выключить") if LRN.enabled() else ("выкл", "включить")), "callback_data": "xl:0" if LRN.enabled() else "xl:1"}])
    return rows
ORD_RULE = {"tg_stop": "стоп-ордер на вход", "tg_market": "по рынку", "tg_limit": "лимит у линии", "chan_top": "авто: от верхней границы", "chan_bottom": "авто: от нижней границы", "retest_up": "авто: ретест после пробоя вверх", "retest_down": "авто: ретест после пробоя вниз"}


def sg(x, nd=2, unit=""):
    return ("%+." + str(nd) + "f%s") % (x, unit)


def fetch_snapshot():
    import urllib.request
    return json.load(urllib.request.urlopen("http://127.0.0.1:%s/api/claude" % os.environ.get("ACCT_PORT", "18102"), timeout=40))


def order_buttons(oid):
    rec = msgs_load().get(str(oid), {})
    if rec.get("kind") == "proposal": return [[{"text": "✅ Поставить", "callback_data": "a:%d" % oid}, {"text": "❌ Отклонить", "callback_data": "r:%d" % oid}]]
    return [[{"text": "❌ Отменить ордер", "callback_data": "r:%d" % oid}]]


def watch_get(wid):
    for x in (jload(WATCHF, {}).get("items") or []):
        if x.get("id") == wid: return x
    return None


MONCHAT = str(ENV.get("TG_CHAT_MONITOR") or "")      # канал «Монитор»: посты «ждём» (без звука, только отметка «здесь надо было заходить») и карточка «Радар»
MON_OFF = 10 ** 7        # ключ сообщения канала «Монитор» в журналах (tg_posts, tg_msgs, база обучения) = настоящий message_id + MON_OFF: ключи двух чатов не пересекаются


def kmid(chat, mid): return int(mid) + MON_OFF if (MONCHAT and str(chat) == MONCHAT) else int(mid)
def rmid(k): return int(k) - MON_OFF if int(k) >= MON_OFF else int(k)          # ключ -> настоящий message_id
def kchat(k): return MONCHAT if int(k) >= MON_OFF else CHAT                    # ключ -> чат сообщения
def route_cfg(): return jload(os.path.join(D, "tg_route_cfg.json"), {})       # {"enabled": true, "radar_tick": 45}; {"enabled": false} вернёт все посты в основной чат
def mon_on(): return bool(MONCHAT) and bool(route_cfg().get("enabled", True))


POSTSF = os.path.join(os.path.dirname(MSGF), "tg_posts.jsonl")      # журнал постов слежения: чтобы связывать посты пары в цепочку и отмечать моменты задним числом


def post_add(rec):
    try:
        with open(POSTSF, "a", encoding="utf-8") as f: f.write(json.dumps(rec, ensure_ascii=False, separators=(",", ":")) + "\n")
    except Exception as e: log("post_add: %s" % e)


def posts_tail(n=3000):
    try: lines = open(POSTSF, encoding="utf-8").read().split("\n")[-n:]
    except OSError: return []
    out = []
    for ln in lines:
        try: out.append(json.loads(ln))
        except Exception: pass
    return out


def post_get(mid): return next((p for p in reversed(posts_tail()) if p.get("mid") == mid), None)
def post_last_mid(sym, chat=None):
    """Ключ последнего поста пары (в заданном чате, если указан: ответить можно только в том же чате)."""
    for p in reversed(posts_tail()):
        if p.get("sym") == sym and p.get("mid") and (chat is None or str(kchat(p["mid"])) == str(chat)): return p["mid"]
    return None


def retro_row(done=False):
    return [{"text": "📝 Отмечено: здесь надо было заходить" if done else "🎯 Здесь надо было заходить", "callback_data": "xn" if done else "xr"}]


def express_on():
    m = mode_state(); return bool(m.get("express")) and m.get("mode") == "monitor"


def watch_buttons(wid, kind, V=None, retro_done=False):
    off = [{"text": "🔕 Отключить алерты", "callback_data": "al:0"}]
    if express_on():     # экспресс: слежение уже идёт само, «Продолжать» не нужно
        if V is None: V = (msgs_load().get("w%d" % wid) or {}).get("v")
        rows = [[{"text": "📌 Выставить ордер", "callback_data": "wp:%d" % wid}, {"text": "❌ Отклонить", "callback_data": "wr:%d" % wid}, {"text": "⏹ Стоп", "callback_data": "ws:%d" % wid}]]
        if V and V.get("call") == "enter" and lok(V):
            if V.get("ans") is None: rows.append([{"text": "✅ Согласен открыть сейчас", "callback_data": "xa:%d:1" % wid}, {"text": "🚫 Не согласен", "callback_data": "xa:%d:0" % wid}])
            else: rows.append([{"text": "📝 Записано: %s" % ("согласен" if V["ans"] else "не согласен"), "callback_data": "xn"}])
        if V and lok(V): rows.append(retro_row(retro_done))
        return rows + [[{"text": "⚡ Выключить экспресс", "callback_data": "ex:0"}] + off]
    if kind != "alert" and (watch_get(wid) or {}).get("keep"):     # галочка «Следить» (страница): вопроса о продолжении нет
        return [[{"text": "📌 Выставить ордер", "callback_data": "wp:%d" % wid}, {"text": "⏹ Перестать следить", "callback_data": "ws:%d" % wid}], off]
    if kind == "alert": return [[{"text": "👁 Следить", "callback_data": "wa:%d" % wid}, {"text": "❌ Отклонить", "callback_data": "wr:%d" % wid}], off]
    return [[{"text": "▶️ Продолжать следить", "callback_data": "wc:%d" % wid}, {"text": "⏹ Перестать следить", "callback_data": "ws:%d" % wid}], [{"text": "📌 Выставить ордер", "callback_data": "wp:%d" % wid}], off]


def slots_cap():
    """(слотов по балансу, открытых позиций, баланс): файл tg_slots.json пишет chan_orders через tg_gate; нет файла -> (3, 0, None)."""
    s = jload(os.path.join(D, "tg_slots.json"), {}); return int(s.get("slots", 3)), int(s.get("open", 0)), s.get("equity")


def eff_maxw():
    """Лимит одновременных слежений (как в tg_gate.maxw): значение кнопки max_watch, по умолчанию 8, не больше 15; со слотами не связан."""
    return min(int(mode_state().get("max_watch", 8)), 15)


def slots_full():
    """True, если все слоты позиций заняты (tg_slots.json свежий, не старше 15 мин): Автоордер тогда ордер не пытается ставить."""
    s = jload(os.path.join(D, "tg_slots.json"), {})
    return bool(s) and time.time() - float(s.get("t", 0)) < 900 and int(s.get("open", 0)) >= int(s.get("slots", 3))


def ao_on():
    m = mode_state(); return m.get("mode") == "monitor" and bool(m.get("express")) and bool(m.get("autoorder"))


AO_TGT = {0.25: "q1", 0.5: "mid", 0.75: "q3", 1.0: "opp"}


def ao_pick(V, B):
    """Что ставит Автоордер по мнению бота: (setup, цель) или None. Отбой: цель по статистике (доля высоты канала); пробой: 0.5 высоты канала за линией. Вход всегда по рынку."""
    if V and V.get("call") == "enter":
        f = float((V.get("plan") or {}).get("f") or 0.5); return "bounce", AO_TGT.get(f) or "f%.2f" % f
    if B and B.get("call") == "enter": return "breakout", "h05"
    return None


def fitcap(cap, lim=1020):
    """Подпись не длиннее lim: через tg_fit (сжатие строк), без модуля или при сбое - обрезка по длине."""
    try:
        if FIT: return FIT.fit(cap, lim)
    except Exception as e: log("fit: %s" % e)
    return cap if len(cap) <= lim else cap[:lim - 3] + "..."


def send_watch(wid, kind):
    w = watch_get(wid)
    if not w: return
    key = "w%d" % wid; m = msgs_load(); old = m.get(key)
    if old and kind == "update":     # у предыдущего графика этой пары снимаем кнопки (в экспрессе остаётся только отметка «здесь надо было заходить»)
        try:
            keep = [retro_row(bool(LRN and LRN.has_mark(old["mid"], 2)))] if (old.get("v") and lok(old.get("v"))) else []
            api("editMessageReplyMarkup", chat_id=kchat(old["mid"]), message_id=rmid(old["mid"]), reply_markup={"inline_keyboard": keep})
        except Exception as e: log("strip old buttons: %s" % e)
    kl = jload(klf(w["sym"], w.get("tf")), [])
    cap = T.caption_watch(w, kind); V = None; Bk = None; auto = None
    if w.get("keep") and not express_on(): cap += "\n🔒 Галочка «Следить»: без вопросов, без сна"
    try:
        rgl = RG.line(w.get("side")) if RG else ""
        if rgl: cap += "\n" + rgl
    except Exception as e: log("regime line: %s" % e)
    try:
        b1l = B1.line() if B1 else ""
        if b1l: cap += "\n" + b1l
    except Exception as e: log("btc1m line: %s" % e)
    if X and not express_on():     # в экспрессе RSI 5m виден строкой условия в мнении бота
        try:
            r5l = X.rsi5_line(w, kl)
            if r5l: cap += "\n" + r5l
        except Exception as e: log("rsi5 line: %s" % e)
    if HT and not express_on():     # без мнения бота: цвет, тело от среднего и фаза свечей H1/H4 строкой
        try:
            hl = HT.line(w["sym"])
            if hl: cap += "\n" + hl
        except Exception as e: log("htf line: %s" % e)
    if X and express_on():     # экспресс: добавляем мнение бота (заходить или ждать) и, если заходить, подсказку из журнала
        try:
            V = X.verdict(w, kl)
            if V:
                try: Bk = X.verdict_break(w, kl) if hasattr(X, "verdict_break") else None
                except Exception as e: log("express break: %s" % e); Bk = None
                note = ""
                if V["call"] == "enter" and lok(V):
                    try: note = LRN.note(V)
                    except Exception as e: log("learn note: %s" % e)
                pc = None
                try: pc = PST.compose(w, V, Bk) if PST else None       # компактный пост: вердикт, параметры ✓/✗ по строке; None -> прежний длинный
                except Exception as e: log("post compose: %s" % e)
                if pc: cap = pc + (("\n" + note) if note else "")
                else: cap = cap.replace("\nСледить или отклонить?", "\n⚡ Экспресс: слежу автоматически.") + "\n\n" + V["text"] + (("\n" + note) if note else "") + (("\n\n" + Bk["text"]) if Bk else "")
                if ao_on():
                    auto = ao_pick(V, Bk)
                    if auto and slots_full(): cap += "\n\n🤖 Все слоты позиций заняты: ордер не ставлю."; auto = None
                    elif auto: cap += "\n\n🤖 Автоордер: ставлю %s по рынку (цель: %s)." % ("пробой" if auto[0] == "breakout" else "отбой", auto[1])
        except Exception as e: log("express verdict: %s" % e); V = None; auto = None
    cap = fitcap(cap)
    prop = bool(V and V.get("call") == "enter") or bool(Bk and Bk.get("call") == "enter")     # предложение «заходить» остаётся в основном чате; «ждём» уходит в канал «Монитор»
    dest = MONCHAT if (mon_on() and X and express_on() and V is not None and not prop) else CHAT
    btn = [retro_row(False)] if (dest == MONCHAT and V and lok(V)) else ([] if dest == MONCHAT else watch_buttons(wid, kind, V))
    prev = post_last_mid(w["sym"], dest); photo = True       # ответ на предыдущий пост этой пары в том же чате: в Telegram виден как цитата, нажатие переносит к нему
    rto = rmid(prev) if prev else None; silent = dest == MONCHAT
    try: r = T.send_photo(T.render_watch(w, kl), cap, btn, reply_to=rto, chat=dest, silent=silent)
    except Exception as e:
        log("render watch fail %s: %s" % (wid, e)); r = T.send_text(cap, btn, reply_to=rto, chat=dest, silent=silent); photo = False
    mid_new = kmid(dest, r["result"]["message_id"])
    m = msgs_load(); m[key] = {"mid": mid_new, "cap": cap, "kind": kind, "photo": photo, "chat": "mon" if dest == MONCHAT else "main"}
    if V: m[key]["v"] = {k: V.get(k) for k in ("call", "feat", "plan", "geo", "t", "sym", "side", "b1", "rg", "tf")}; m[key]["v"]["ans"] = None
    msgs_save(m)
    post_add({"mid": mid_new, "wid": wid, "sym": w["sym"], "kind": kind, "ts": int(time.time() * 1000), "prev": prev, "v": m[key].get("v"), "chat": "mon" if dest == MONCHAT else "main"})
    if SH and not auto:     # теневая бумажная позиция: сигнал «заходить», который не стал ордером Автоордера (на счёт не влияет, tg_shadow.py)
        try:
            if (V and V.get("call") == "enter") or (Bk and Bk.get("call") == "enter"): SH.record(w, V, Bk, mid_new, "mon" if dest == MONCHAT else "main", ao_pick(V, Bk))
        except Exception as e: log("shadow record: %s" % e)
    if auto and ao_on():     # Автоордер: ставим через тот же путь, что кнопка «Выставить ордер» (w_place), отметка auto
        inbox({"type": "w_place", "wid": wid, "entry": "market", "target": auto[1], "setup": auto[0], "auto": 1}); log("autoorder %s %s %s" % (wid, auto[0], auto[1]))
        if auto[0] == "bounce" and V and lok(V):     # Автоордер = автоматическое «Согласен открыть сейчас»: запись в базу обучения как при нажатии кнопки (пробой в базу отбоя не пишем: другое направление плана)
            try:
                LRN.record(V, 1, wid, mid_new); mm = msgs_load(); rec_ = mm.get(key) or {}
                if rec_.get("v"): rec_["v"]["ans"] = 1; mm[key] = rec_; msgs_save(mm)
            except Exception as e: log("autoorder learn: %s" % e)
        elif auto[0] == "breakout" and Bk and lok(Bk):     # база по пробоям (отдельная от базы отбоев)
            try: LRN.record_brk(Bk, 1, wid, mid_new)
            except Exception as e: log("autoorder learn brk: %s" % e)


def edit_watch(wid, status, buttons=None):
    m = msgs_load(); rec = m.get("w%d" % wid)
    if not rec: api("sendMessage", chat_id=CHAT, text="Слежение %d: %s" % (wid, status)); return
    ch = kchat(rec["mid"]); rm = rmid(rec["mid"])
    if buttons is None and ch == MONCHAT and rec.get("v") and lok(rec.get("v")): buttons = [retro_row(bool(LRN.has_mark(rec["mid"], 2)))]     # у последнего поста «Монитора» отметка остаётся и после конца слежения
    cap = fitcap(rec["cap"], 1020 - len(status) - 2) + "\n\n" + status; kb = {"inline_keyboard": buttons or []}
    try:
        if rec.get("photo"): api("editMessageCaption", chat_id=ch, message_id=rm, caption=cap, reply_markup=kb)
        else: api("editMessageText", chat_id=ch, message_id=rm, text=cap, reply_markup=kb)
    except Exception as e: log("edit watch fail %s: %s" % (wid, e))


def plan_price(w, setup, entry):
    """Цена входа для выбранного сетапа/типа входа (те же формулы, что _tg_mkorder в chan_orders). Возвращает (цена, ошибка)."""
    L = w.get("last") or {}
    if L.get("Rn") is None: return None, "нет данных канала"
    a = float(L["atr"]); R, S = float(L["Rn"]), float(L["Sn"]); px = float(L["c"])
    up = (w.get("line") or ("upper" if w["side"] == "short" else "lower")) == "upper"; line = R if up else S; brk = setup == "k"
    s = (1 if up else -1) if brk else (-1 if up else 1)
    if brk:
        if entry == "market": return px, None
        if entry == "stop":
            price = line + s * 0.15 * a
            return (price, None) if (price - px) * s > 0.05 * a else (None, "цена уже за уровнем стоп-ордера (%s): выберите вход по рынку" % T.fmt_px(price))
        price = line + s * 0.1 * a
        return (price, None) if (px - price) * s >= 0.15 * a else (None, "ретест невозможен: цена ещё не ушла за линию (линия %s)" % T.fmt_px(line))
    if entry == "market": return px, None
    if entry == "limit": return (line if ((s < 0 and px < line) or (s > 0 and px > line)) else px), None
    price = (float(L["l"]) if s < 0 else float(L["h"])) + s * 0.1 * a
    return (price, None) if (price - px) * s > 0.05 * a else (None, "цена уже за уровнем стоп-ордера (%s): выберите вход по рынку" % T.fmt_px(price))


def target_options(w, entry, setup="b"):
    """Цели с оценкой прибыли и R:R. setup: b (отбой от линии) | k (пробой линии). Возвращает (список (подпись, код), ошибка)."""
    price, err = plan_price(w, setup, entry)
    if err: return [], err
    L = w.get("last") or {}; a = float(L["atr"]); R, S = float(L["Rn"]), float(L["Sn"]); H = R - S
    up = (w.get("line") or ("upper" if w["side"] == "short" else "lower")) == "upper"; line = R if up else S; brk = setup == "k"
    s = (1 if up else -1) if brk else (-1 if up else 1)
    risk = max(1.2 * a, 0.005 * price); out = []
    if brk: items = (("h05", "0.5 высоты канала за линией", 0.5), ("h1", "1 высота канала за линией", 1.0), ("h15", "1.5 высоты канала за линией", 1.5))
    else: items = (("opp", "противоположная линия", None), ("mid", "середина канала", 0.5), ("q1", "1/4 канала", 0.25), ("q3", "3/4 канала", 0.75))
    for code, label, f in items:
        if brk: tp = line + s * f * H
        else: tp = ((S + 0.1 * a) if s < 0 else (R - 0.1 * a)) if f is None else ((R - f * H) if s < 0 else (S + f * H))
        gain = (tp - price) * s
        if gain < max(0.0015 * price, 0.5 * a): out.append(("%s · уже пройдена/слишком близко" % label, "x")); continue
        out.append(("%s · +%.2f%% · R:R %.1f" % (label, gain / price * 100, gain / risk), code))
    return out, None


def setup_menu(w, wid):
    up = (w.get("line") or ("upper" if w["side"] == "short" else "lower")) == "upper"
    bs, ks = ("SHORT", "LONG") if up else ("LONG", "SHORT"); ln = "верхней" if up else "нижней"
    return [[{"text": "↩️ Отбой: %s от %s линии" % (bs, ln), "callback_data": "wps:%d:b" % wid}], [{"text": "💥 Пробой: %s через %s линию" % (ks, "верхнюю" if up else "нижнюю"), "callback_data": "wps:%d:k" % wid}], [{"text": "↩ назад", "callback_data": "wpb:%d" % wid}]]


def entry_menu(wid, setup):
    if setup == "k": rows = [[{"text": "📈 По рынку", "callback_data": "wpe:%d:k:market" % wid}], [{"text": "🎯 Стоп-ордер за линией", "callback_data": "wpe:%d:k:stop" % wid}], [{"text": "📌 Лимит на ретесте", "callback_data": "wpe:%d:k:limit" % wid}]]
    else: rows = [[{"text": "📈 По рынку", "callback_data": "wpe:%d:b:market" % wid}], [{"text": "📌 Лимит у линии", "callback_data": "wpe:%d:b:limit" % wid}], [{"text": "🎯 Стоп-ордер (после движения от линии)", "callback_data": "wpe:%d:b:stop" % wid}]]
    return rows + [[{"text": "↩ назад", "callback_data": "wp:%d" % wid}]]


def send_order(o, kind):
    kl = jload(klf(o["sym"], o.get("tf")), [])
    cap = T.caption_order(o, ACCT)
    if kind == "proposal":
        cap += "\n\n⏳ Нужно решение до %s (Киев). Без ответа ордер не ставится." % hhmm(o["ans_deadline"])
        btn = [[{"text": "✅ Поставить", "callback_data": "a:%d" % o["id"]}, {"text": "❌ Отклонить", "callback_data": "r:%d" % o["id"]}]]
    elif o.get("src_watch"):
        cap += "\n\n✅ Ордер выставлен вами из слежения (вход %s)." % ("по рынку" if o.get("rule") == "tg_market" else "лимитом у линии")
        btn = [[{"text": "❌ Отменить ордер", "callback_data": "r:%d" % o["id"]}]]
    else:
        cap += "\n\n🤖 Авто: ордер выставлен."
        btn = [[{"text": "❌ Отменить ордер", "callback_data": "r:%d" % o["id"]}]]
    try:
        r = T.send_photo(T.render_order(o, kl), cap, btn); photo = True
    except Exception as e:
        log("render fail %s: %s" % (o["id"], e)); r = T.send_text(cap, btn); photo = False
    m = msgs_load(); m[str(o["id"])] = {"mid": r["result"]["message_id"], "cap": cap, "kind": kind, "photo": photo}; msgs_save(m)


def edit_order(oid, status, buttons=None):
    m = msgs_load(); rec = m.get(str(oid))
    if not rec: api("sendMessage", chat_id=CHAT, text="Ордер %s: %s" % (oid, status)); return
    cap = rec["cap"] + "\n\n" + status; rec["cap_now"] = cap; msgs_save(m)
    kb = {"inline_keyboard": buttons or []}
    try:
        if rec.get("photo"): api("editMessageCaption", chat_id=CHAT, message_id=rec["mid"], caption=cap, reply_markup=kb)
        else: api("editMessageText", chat_id=CHAT, message_id=rec["mid"], text=cap, reply_markup=kb)
    except Exception as e: log("edit fail %s: %s" % (oid, e))


def handle_event(ev):
    t = ev.get("type"); oid = ev.get("id")
    if t in ("proposal", "placed"):
        o = load_order(oid)
        if o: send_order(o, t)
    elif t == "approved":
        if ev.get("ok"): edit_order(oid, "✅ Принято: ордер поставлен (с %s)" % hhmm(ev["placed_t"]))
        else: edit_order(oid, "⚠️ " + ev.get("why", "не удалось"))
    elif t == "rejected":
        if ev.get("ok"): edit_order(oid, "❌ Отклонено (%s)" % REASON_RU.get(ev.get("code"), ev.get("code")))
        else: edit_order(oid, "⚠️ " + ev.get("why", "не удалось"))
    elif t == "missed":
        m = mode_state(); edit_order(oid, "⏱ Пропущено (нет ответа). Подряд: %d из %d" % (ev.get("n", 0), m.get("max_missed", 3)))
    elif t == "stale": edit_order(oid, "↻ Устарело: %s" % ev.get("why", ""))
    elif t == "live1m":     # живая проверка BTC 1m в момент открытия (chan_orders._live1m_gate)
        try:
            bo, bc = float(ev["o"]), float(ev["c"]); pc = (bc / bo - 1) * 100 if bo else 0.0
            cn = "BTC" if (ev.get("src") == "btc" or not ev.get("sym")) else ev["sym"]     # свеча какой пары проверялась
            way = "short" if ev.get("side") == "short" else "long"
            dist = (", цена %+.2f ATR от линии (лимит %.2f)" % (ev["moved"], ev["mx"])) if ev.get("moved") is not None and ev.get("mx") is not None else ""
            if ev.get("state") == "wait":
                edit_order(oid, "⏳ Вход не открыт: свеча %s 1m не по ходу %s (%+.3f%%)%s. Повторю проверку, попытка %s, %s" % (cn, way.upper(), pc, dist, ev.get("n"), datetime.fromtimestamp(ev.get("ts", 0) / 1000, T._tz()).strftime("%H:%M:%S")), [[{"text": "❌ Отменить ордер", "callback_data": "r:%d" % oid}]])
            else:
                edit_order(oid, "✅ Свеча %s 1m по ходу %s (%+.3f%%): вход открыт, попыток %s%s" % (cn, way.upper(), pc, ev.get("n"), dist))
        except Exception as e: log("live1m event fail %s: %s" % (oid, e))
    elif t == "alert": send_watch(ev["wid"], "alert")
    elif t == "watch_update": send_watch(ev["wid"], "update")
    elif t == "watch_ack":
        wid = ev.get("wid")
        if not ev.get("ok") and ev.get("auto") and ("слоты" in str(ev.get("why")) or "по паре уже есть" in str(ev.get("why"))): log("autoorder skipped %s: %s" % (wid, ev.get("why")))
        elif not ev.get("ok") and ev.get("auto"): edit_watch(wid, "🤖 Автоордер не поставлен: %s" % ev.get("why", "не получилось"), watch_buttons(wid, "update"))
        elif not ev.get("ok"): api("sendMessage", chat_id=CHAT, text="⚠️ Слежение %s: %s" % (wid, ev.get("why", "не получилось")))
        elif ev.get("what") == "follow": edit_watch(wid, "👁 Слежу. Первый график ниже, дальше после закрытия каждой свечи.", watch_buttons(wid, "update") if express_on() else None)
        elif ev.get("what") == "continue": edit_watch(wid, "▶️ Продолжаю следить.")
    elif t == "watch_end":
        wid = ev.get("wid"); why = ev.get("why", "")
        if ev.get("code"): why += " (%s)" % REASON_RU.get(ev["code"], ev["code"])
        if ev.get("missed"): why += ". Пропущено подряд: %d из %d" % (ev["missed"], mode_state().get("max_missed", 3))
        keep = None
        if ev.get("auto"):     # после Автоордера у поста остаётся отметка «здесь надо было заходить»
            rec = msgs_load().get("w%d" % wid) or {}
            if rec.get("v") and lok(rec.get("v")): keep = [retro_row(bool(LRN.has_mark(rec.get("mid"), 2)))]
        edit_watch(wid, "⏹ " + why, keep)
    elif t == "web_pos":     # действие со страницы онлайн по позиции (порт 18111)
        try:
            fp_ = lambda v: ("%.8g" % float(v)) if v not in (None, "") else "—"
            a = ev.get("act"); nm = "#%s %s %s" % (ev.get("id"), str(ev.get("sym", "")).replace("USDT", ""), str(ev.get("side", "")).upper())
            what = {"close": "закрыта по рынку (~%s)" % fp_(ev.get("px")), "stop": "стоп → %s" % fp_(ev.get("price")), "tp": "цель → %s" % fp_(ev.get("price")), "tp_auto": "цель возвращена автоматике",
                    "auto": "стоп возвращён автоматике", "trail": "трейлинг %s%% от цены" % ev.get("pct")}.get(a, str(a))
            extra = ""
            if a == "close" and ev.get("net_pct") is not None: extra = "\nИтог: %+.2f%%%s%s" % (float(ev["net_pct"]), (", %+.2f R" % float(ev["r_mult"])) if ev.get("r_mult") is not None else "", (", %+.3f $" % float(ev["pnl_usd"])) if ev.get("pnl_usd") is not None else "")
            api("sendMessage", chat_id=CHAT, text="🖥 Со страницы: позиция %s: %s\nВход %s · стоп %s · цель %s · цена %s%s" % (nm, what, fp_(ev.get("entry")), fp_(ev.get("stop")), fp_(ev.get("tp")), fp_(ev.get("px")), extra))
        except Exception as e: log("web_pos event: %s" % e)
    elif t == "web_ord":     # действие со страницы онлайн по ждущему ордеру
        try:
            fp_ = lambda v: ("%.8g" % float(v)) if v not in (None, "") else "—"
            nm = "#%s %s %s" % (ev.get("id"), ev.get("sym"), str(ev.get("side", "")).upper()); b = ev.get("from") or {}; a = ev.get("to") or {}
            if ev.get("act") == "ord_cancel": txt = "🖥 Со страницы: ордер %s отменён\nВход %s · стоп %s · цель %s · цена %s" % (nm, fp_(b.get("price")), fp_(b.get("stop")), fp_(b.get("tp")), fp_(ev.get("px")))
            else:
                ch = [("вход", "price"), ("стоп", "stop"), ("цель", "tp")]; lines = ["%s: %s → %s" % (n_, fp_(b.get(k)), fp_(a.get(k))) for n_, k in ch if b.get(k) != a.get(k)]
                txt = "🖥 Со страницы: ордер %s изменён\n%s\nЦена сейчас %s. Автоматика этот ордер больше не пересчитывает." % (nm, "\n".join(lines) or "без изменений", fp_(ev.get("px")))
            api("sendMessage", chat_id=CHAT, text=txt)
        except Exception as e: log("web_ord event: %s" % e)
    elif t == "watch_keep":     # галочка «Следить» на странице онлайн: сообщений о включении и снятии нет (тихо); у алерта убираем кнопки
        try:
            wid = ev.get("wid")
            if ev.get("on") and ev.get("was") == "alert": edit_watch(wid, "👁 Слежу (галочка на странице). Первый график ниже.", []); send_watch(wid, "update")
        except Exception as e: log("watch_keep event: %s" % e)
    elif t == "max_watch":
        api("sendMessage", chat_id=CHAT, text="👁 Слежений одновременно: %d (максимум сейчас %d: столько сделок позволяет баланс).%s" % (ev.get("n", 0), ev.get("cap", 0), "\nПросили %s, ограничено максимумом." % ev.get("asked") if ev.get("asked") and ev.get("asked") != ev.get("n") else ""), reply_markup={"inline_keyboard": menu()})
    elif t == "autoorder":
        if ev.get("refused"): api("sendMessage", chat_id=CHAT, text="🤖 Автоордер доступен только в режиме Монитор с включённым экспрессом.", reply_markup={"inline_keyboard": menu()})
        else: api("sendMessage", chat_id=CHAT, text=("🤖 Автоордер включён.\n" if ev.get("on") else "🤖 Автоордер выключен: бот снова только присылает посты.\n") + mode_text(), reply_markup={"inline_keyboard": menu()})
    elif t == "mode":
        txt = mode_text()
        if ev.get("mode") == "sleep": txt += "\nОтменено неподтверждённых ордеров: %d." % ev.get("cancelled", 0)
        api("sendMessage", chat_id=CHAT, text=txt, reply_markup={"inline_keyboard": menu()})
    elif t == "express":
        if ev.get("refused"): api("sendMessage", chat_id=CHAT, text="⚡ Экспресс доступен только в режиме Монитор. Сначала включите Монитор: /mode", reply_markup={"inline_keyboard": menu()})
        else: api("sendMessage", chat_id=CHAT, text=("⚡ Экспресс слежение включено.\n" if ev.get("on") else "⚡ Экспресс выключен: счётчик пропусков и таймер снова действуют.\n") + mode_text(), reply_markup={"inline_keyboard": menu()})
    elif t == "tf":
        tf = ev.get("tf") or "5m"
        if ev.get("ok") is False: api("sendMessage", chat_id=CHAT, text="⏱ Неизвестный таймфрейм.", reply_markup={"inline_keyboard": menu()})
        elif ev.get("same"): api("sendMessage", chat_id=CHAT, text="⏱ Таймфрейм сканера уже %s." % TFRU.get(tf, tf), reply_markup={"inline_keyboard": menu()})
        else: api("sendMessage", chat_id=CHAT, text="⏱ Таймфрейм сканера: %s.\nАлерты и слежения прежнего таймфрейма сняты (%d). Каналы и сигналы теперь по свечам %s; первые алерты придут в течение минуты (по парам, у которых последняя закрытая свеча у линии). Авто, ордера по правилам Авто и сопровождение позиций остаются на 5м.\n\n%s" % (TFRU.get(tf, tf), ev.get("cancelled", 0), TFRU.get(tf, tf), mode_text()), reply_markup={"inline_keyboard": menu()})
    elif t == "alerts":
        off = bool(ev.get("off")); n = ev.get("cancelled", 0)
        txt = ("🔕 Алерты отключены. Новых алертов не будет" + (", алерты без ответа сняты (%d)" % n if n else "") + ". Идущие слежения продолжаются. Выставленные ордера и позиции работают как раньше, таймер идёт.\nВключить: кнопка ниже или /alerts") if off else "🔔 Алерты включены. Новые касания линий снова будут приходить."
        api("sendMessage", chat_id=CHAT, text=txt, reply_markup={"inline_keyboard": menu(off)})
    elif t == "sleep":
        why = {"missed": "пропущено подряд %s предложений" % ev.get("n"), "timer": "истёк таймер монитора"}.get(ev.get("why"), "")
        api("sendMessage", chat_id=CHAT, text="😴 Ухожу в сон: %s.\nОтменено неподтверждённых ордеров: %d. Открытые позиции продолжает вести бот (стоп, безубыток, трейлинг).\nВключить снова: /mode" % (why, ev.get("cancelled", 0)), reply_markup={"inline_keyboard": menu()})
    elif t == "filled":
        o = load_order(oid)
        if o: api("sendMessage", chat_id=CHAT, text="▶️ Позиция #%s открыта: %s %s по %s (%s, ордер #%s)." % (ev.get("pos"), o["sym"], o["side"].upper(), T.fmt_px(o.get("fill_px") or o["price"]), ORD_RULE.get(o.get("rule"), "лимит"), oid), reply_markup={"inline_keyboard": REFRESH + MENU[:1]})


_sh_t = [0.0]; _res_t = [0.0]; _pos_t = [0.0]; _rev_t = [0.0]; _rb_t = [0.0]; _rg_t = [0.0]


def outbox_loop():
    while True:
        try:
            try: off = int(open(OUTOFF).read().strip() or 0)
            except Exception: off = 0
            try: size = os.path.getsize(OUTF)
            except OSError: size = 0
            if off > size: off = 0
            if size > off:
                with open(OUTF, "rb") as f: f.seek(off); data = f.read()
                cut = data.rfind(b"\n")
                if cut >= 0:
                    for ln in data[:cut + 1].split(b"\n"):
                        if not ln.strip(): continue
                        try: handle_event(json.loads(ln.decode("utf-8", "replace")))
                        except Exception: log("event error: " + traceback.format_exc()[-400:])
                    with open(OUTOFF, "w") as f: f.write(str(off + cut + 1))
        except Exception: log("outbox loop error: " + traceback.format_exc()[-400:])
        if LRN and time.time() - _res_t[0] > 300:      # раз в 5 минут дописываем исходы (цель/стоп) к записям журнала
            _res_t[0] = time.time()
            try: LRN.resolve(lambda sym: jload("/tmp/klcache/%s_5m_1000.json" % sym, []))
            except Exception: log("learn resolve: " + traceback.format_exc()[-300:])
        if RG and time.time() - _rg_t[0] > 120:      # режим рынка: пересчёт (внутри не чаще раза в 5 мин)
            _rg_t[0] = time.time()
            try: RG.update()
            except Exception: log("regime: " + traceback.format_exc()[-300:])
        if RV and time.time() - _rev_t[0] > 120:      # разбор закрытых сделок: сообщение с анализом и коррекциями
            _rev_t[0] = time.time()
            try:
                for rv in RV.run(limit=3):
                    kb = [[{"text": lab, "callback_data": "cr:%d" % hid}] for hid, lab in rv["buttons"]]
                    api("sendMessage", chat_id=RVCHAT, text=rv["text"][:4000], **({"reply_markup": {"inline_keyboard": kb}} if kb else {}))
            except Exception: log("review: " + traceback.format_exc()[-400:])
        if LRN and time.time() - _rb_t[0] > 300 and hasattr(LRN, "resolve_brk"):
            _rb_t[0] = time.time()
            try: LRN.resolve_brk(lambda sym: jload("/tmp/klcache/%s_5m_1000.json" % sym, []))
            except Exception: log("learn resolve brk: " + traceback.format_exc()[-300:])
        if TGT and time.time() - _pos_t[0] > 300:      # самообучение цели: закрытые позиции счёта -> дальность отбоя в выборку (tg_target.py)
            _pos_t[0] = time.time()
            try: TGT.learn_positions(limit=2)
            except Exception: log("learn positions: " + traceback.format_exc()[-300:])
        # тени v2: движок работает в своём потоке (SH.loop), сообщения в канал шлёт shadow_tg_loop
        time.sleep(2)


def status_text():
    """Карточка счёта: режим, баланс бумажного счёта (pos.snapshot через acct-api), открытые позиции (пара, net%, pnl, БУ). Входы/стопы/цели без графика не показываем."""
    orders = jload(ORDF, []); pend = sum(1 for o in orders if o.get("status") == "pending"); prop = sum(1 for o in orders if o.get("status") == "proposed")
    out = [mode_text(), ""]
    ws = [x for x in (jload(WATCHF, {}).get("items") or []) if x.get("status") in ("alert", "watching")]
    if ws: out += ["Графиков в работе: %d из %d" % (len(ws), eff_maxw())] + ["· %s %s — %s" % (x["sym"], x["side"].upper(), "ждёт вашего решения" if x["status"] == "alert" else "слежу (%d св.)" % x.get("updates", 0)) for x in ws] + [""]
    try:
        sn = fetch_snapshot(); a = sn["account"]; opn = sn.get("open", [])
        tot = a["equity"] - a["start"]; totp = tot / a["start"] * 100
        out += ["💼 Счёт «%s» (бумажный: старт %.0f $, плечо %d×, ставка %.0f $)" % (ACCT, a["start"], a["lev"], a["stake"]),
                "%.2f $   %s $ (%s)" % (a["equity"], sg(tot), sg(totp, 2, "%")),
                "Баланс кошелька: %.2f $" % (a["start"] + a["realized"]), "Нереализованный PnL: %s $" % sg(a["unreal"]),
                "В марже: %.2f $" % a["open_margin"], "Доступно: %.2f $" % a["free"], "",
                "Ордеров ждут исполнения: %d · ждут вашего решения: %d" % (pend, prop), "Открытых позиций: %d" % len(opn)]
        for p in opn[:8]:
            be = "БУ: да" if p.get("armed") else "БУ: нет"
            part = " · часть закрыта" if p.get("rem", 1) < 0.999 else ""
            out.append("· %s %s · net %s · %s $ · %s%s" % (str(p["sym"]).replace("USDT", ""), p["side"].upper(), sg(p["unreal_pct"], 2, "%"), sg(p["unreal_usd"]), be, part))
    except Exception as e:
        log("snapshot fail: %s" % e); out += ["Ордеров ждут исполнения: %d · ждут вашего решения: %d" % (pend, prop), "⚠️ Баланс и позиции сейчас получить не удалось."]
    return "\n".join(out)


def status_data(sn=None):
    """Данные для картинки-карточки счёта (tg_notify.render_status)."""
    m = mode_state(); orders = jload(ORDF, [])
    pend = sorted([o for o in orders if o.get("status") == "pending"], key=lambda x: x["id"]); prop = sum(1 for o in orders if o.get("status") == "proposed"); now = int(time.time() * 1000)
    mo = m.get("mode", "auto"); info = []
    if mo == "sleep": info.append("Новых ордеров и уведомлений нет. Открытые позиции продолжает вести бот.")
    elif mo == "monitor":
        parts = (["Таймер до %s" % hhmm(m["until"])] if m.get("until") else []) + ["пропущено подряд %d из %d" % (m.get("missed", 0), m.get("max_missed", 3))]
        info.append(" · ".join(parts))
        if m.get("alerts_off"): info.append("Новые алерты отключены (идущие слежения продолжаются)")
        if m.get("express"): info.append("⚡ Экспресс: анализ после каждой свечи, пропуски и таймер не действуют")
    else: info.append("Бот ставит ордера сам и присылает график.")
    ws = [x for x in (jload(WATCHF, {}).get("items") or []) if x.get("status") in ("alert", "watching")]
    d = {"acct": ACCT, "sub": "", "mode": mo, "mode_ru": {"sleep": "Сон", "monitor": "Монитор", "auto": "Авто"}.get(mo, mo), "info": info, "equity": None, "tiles": [], "positions": [],
         "orders": {"pend": len(pend), "prop": prop, "rows": [(o["sym"], o["side"].upper(), "%s · вход %s · цель %s · через %d мин" % (ORD_RULE.get(o.get("rule"), o.get("rule")), T.fmt_px(o["price"]), T.fmt_px(o["tp"]), max(0, int((o["expire_t"] - now) / 60000)))) for o in pend[:5]]},
         "watches": [("%s %s: %s" % (x["sym"], x["side"].upper(), "ждёт вашего решения" if x["status"] == "alert" else "слежу (%d св.)" % x.get("updates", 0)), "#e3b341" if x["status"] == "alert" else "#c9d1d9") for x in ws],
         "max_watch": eff_maxw(), "stamp": datetime.now(T._tz()).strftime("%H:%M:%S")}
    try:
        sn = sn if sn is not None else fetch_snapshot(); a = sn["account"]; opn = sn.get("open", []); tot = a["equity"] - a["start"]; wh = "#e6edf3"
        d.update(sub="бумажный счёт · старт %.0f $ · плечо %d× · ставка %.0f $" % (a["start"], a["lev"], a["stake"]), equity=a["equity"], chg_usd=tot, chg_pct=tot / a["start"] * 100,
                 tiles=[("Кошелёк", "%.2f $" % (a["start"] + a["realized"]), wh), ("Нереализ. PnL", "%s $" % sg(a["unreal"]), "#26a69a" if a["unreal"] >= 0 else "#ef5350"), ("В марже", "%.2f $" % a["open_margin"], wh), ("Доступно", "%.2f $" % a["free"], wh)],
                 positions=[{"sym": str(p["sym"]).replace("USDT", ""), "side": p["side"].upper(), "pct": p["unreal_pct"], "usd": p["unreal_usd"], "be": bool(p.get("armed")), "part": p.get("rem", 1) < 0.999} for p in opn[:8]])
    except Exception as e:
        log("snapshot fail: %s" % e); d["sub"] = "бумажный счёт"
    return d


def status_caption(d):
    if d.get("equity") is None: return "Счёт «%s»: баланс и позиции получить не удалось" % ACCT
    return "Счёт «%s»: %.2f $ (%s) · позиций %d · ордеров ждут %d" % (ACCT, d["equity"], sg(d["chg_pct"], 2, "%"), len(d["positions"]), d["orders"]["pend"])


def status_kb():
    rows = [[{"text": "🔄 Обновить", "callback_data": "st"}, {"text": "📋 Ордера", "callback_data": "ol"}]] + MENU[:1]
    mm = menu()
    if len(mm) > len(MENU): rows.extend(mm[len(MENU):])      # в Мониторе: кнопки алертов, экспресса (и обучения)
    return rows


def status_card(msg=None):
    """Карточка счёта картинкой. msg - сообщение с нажатой кнопкой: если это уже картинка, обновляем её на месте, иначе присылаем новую. Если картинку построить не удалось, текстовая карточка."""
    try: d = status_data(); png = T.render_status(d); cap = status_caption(d)
    except Exception:
        log("status render fail: " + traceback.format_exc()[-400:]); txt = status_text()
        if msg and not msg.get("photo"): api("editMessageText", chat_id=CHAT, message_id=msg["message_id"], text=txt, reply_markup={"inline_keyboard": REFRESH + MENU[:1]})
        else: api("sendMessage", chat_id=CHAT, text=txt, reply_markup={"inline_keyboard": REFRESH + MENU[:1]})
        return
    if msg and msg.get("photo"):
        try: T._post("editMessageMedia", {"chat_id": CHAT, "message_id": msg["message_id"], "media": json.dumps({"type": "photo", "media": "attach://photo", "caption": cap}, ensure_ascii=False), "reply_markup": json.dumps({"inline_keyboard": status_kb()})}, {"photo": ("status.png", png, "image/png")})
        except Exception as e: log("status edit media: %s" % e)
    else: T.send_photo(png, cap, status_kb())


def edit_text(msg, **kw):
    """Правка текстового сообщения; если нажата кнопка под картинкой (текст в ней править нельзя), шлём новое сообщение."""
    if msg.get("photo"): api("sendMessage", chat_id=CHAT, text=kw["text"], reply_markup=kw.get("reply_markup"))
    else: api("editMessageText", chat_id=CHAT, message_id=msg["message_id"], **kw)


def last_px(sym):
    kl = jload("/tmp/klcache/%s_5m_1000.json" % sym, [])
    try: return float(kl[-1][4])
    except Exception: return None


def orders_list():
    """Выставленные ордера (pending), которые ещё не исполнились: текст и кнопка отмены на каждый."""
    pend = [o for o in jload(ORDF, []) if o.get("status") == "pending"]
    if not pend: return "📋 Выставленных ордеров нет.", [[{"text": "🔄 Обновить", "callback_data": "ol"}]]
    now = int(time.time() * 1000); lines = ["📋 Выставленные ордера (%d). Рыночные исполняются за секунды и сразу становятся позицией, лимитные ждут цену." % len(pend)]; kb = []
    for o in sorted(pend, key=lambda x: x["id"]):
        px = last_px(o["sym"]); dist = ""
        if px: dist = " · цена ~%s (%s)" % (T.fmt_px(px), sg((o["price"] - px) / px * 100, 2, "%"))
        left = max(0, int((o["expire_t"] - now) / 60000))
        lines.append("#%d %s %s · %s · вход %s · стоп %s · цель %s%s · истекает через %d мин" % (o["id"], o["sym"], o["side"].upper(), ORD_RULE.get(o.get("rule"), o.get("rule")), T.fmt_px(o["price"]), T.fmt_px(o["stop"]), T.fmt_px(o["tp"]), dist, left))
        kb.append([{"text": "❌ Отменить #%d %s %s" % (o["id"], o["sym"], o["side"].upper()), "callback_data": "oc:%d" % o["id"]}])
    kb.append([{"text": "🔄 Обновить", "callback_data": "ol"}])
    return "\n".join(lines), kb


def on_callback(cq):
    data = cq.get("data", ""); msg = cq.get("message") or {}; mid = msg.get("message_id"); cid = cq["id"]
    if cq["from"]["id"] != ADMIN: api("answerCallbackQuery", callback_query_id=cid, text="нет доступа"); return
    p = data.split(":")
    if p[0] == "m":
        if p[1] == "monitor":
            api("answerCallbackQuery", callback_query_id=cid)
            edit_text(msg, text="Монитор: на какое время включить? Счётчик пропусков работает всегда.", reply_markup={"inline_keyboard": [[{"text": "1 ч", "callback_data": "mt:1"}, {"text": "2 ч", "callback_data": "mt:2"}, {"text": "4 ч", "callback_data": "mt:4"}, {"text": "8 ч", "callback_data": "mt:8"}], [{"text": "без таймера", "callback_data": "mt:0"}, {"text": "↩ назад", "callback_data": "mb"}]]})
        else:
            inbox({"type": "mode", "mode": p[1]}); api("answerCallbackQuery", callback_query_id=cid, text="Переключаю: %s" % MODE_RU[p[1]])
    elif p[0] == "ex":
        inbox({"type": "express", "on": p[1] == "1"}); api("answerCallbackQuery", callback_query_id=cid, text="Включаю экспресс…" if p[1] == "1" else "Выключаю экспресс…")
    elif p[0] == "tf":      # выбор таймфрейма сканера слежения
        if len(p) < 2: api("answerCallbackQuery", callback_query_id=cid); tf_picker()
        else: inbox({"type": "tf", "tf": p[1]}); api("answerCallbackQuery", callback_query_id=cid, text="Переключаю таймфрейм: %s" % TFRU.get(p[1], p[1]))
    elif p[0] == "shs": shadow_stats_cb(msg, cid, p)      # меню статистики теней в канале
    elif p[0] == "cr":      # откат коррекции порога
        txt = RV.revert(int(p[1])) if RV else "Самообучение недоступно."
        api("answerCallbackQuery", callback_query_id=cid, text=txt[:180], show_alert="true"); api("sendMessage", chat_id=(msg.get("chat") or {}).get("id", CHAT), text="↩ " + txt)
    elif p[0] == "mw":      # изменить число слежений: запрос числа текстом
        cap = 15; pending_text["mw"] = cap; cur = int(mode_state().get("max_watch", 8))
        api("answerCallbackQuery", callback_query_id=cid)
        api("sendMessage", chat_id=CHAT, text="Сколько слежений вести одновременно? Введите число от 1 до %d (сейчас %d).\nС числом открытых сделок это не связано: слежения ищут точки входа, а ордера бот ставит, только пока есть свободный слот. Чем больше слежений, тем больше постов и пар под наблюдением. /cancel - отмена." % (cap, cur), reply_markup={"force_reply": True, "input_field_placeholder": "число 1-%d" % cap})
    elif p[0] == "ao":
        inbox({"type": "autoorder", "on": p[1] == "1"}); api("answerCallbackQuery", callback_query_id=cid, text="Включаю Автоордер…" if p[1] == "1" else "Выключаю Автоордер…")
    elif p[0] == "xl":
        if LRN: LRN.set_enabled(p[1] == "1")
        api("answerCallbackQuery", callback_query_id=cid, text="Обучение включено" if p[1] == "1" else "Обучение выключено (журнал сохранён)")
        api("sendMessage", chat_id=CHAT, text=mode_text(), reply_markup={"inline_keyboard": menu()})
    elif p[0] == "xn": api("answerCallbackQuery", callback_query_id=cid, text="Ответ уже записан")
    elif p[0] == "xr":      # отметка задним числом: «здесь надо было заходить»
        chn = str((msg.get("chat") or {}).get("id", CHAT)); km = kmid(chn, mid)      # ключ поста: у канала «Монитор» со смещением
        pr = post_get(km); V = (pr or {}).get("v")
        if not V or not LRN or not LRN.enabled(): api("answerCallbackQuery", callback_query_id=cid, text="Обучение выключено или нет данных по этому посту"); return
        if LRN.has_mark(km, 2): api("answerCallbackQuery", callback_query_id=cid, text="Уже отмечено"); return
        try: LRN.record(V, 2, pr.get("wid"), km)
        except Exception as e: log("learn retro: %s" % e); api("answerCallbackQuery", callback_query_id=cid, text="Не удалось записать"); return
        api("answerCallbackQuery", callback_query_id=cid, text="Записал: здесь надо было заходить")
        rec = msgs_load().get("w%d" % (pr.get("wid") or -1)) or {}
        kb = watch_buttons(pr["wid"], rec.get("kind", "update"), rec.get("v"), retro_done=True) if (rec.get("mid") == km and chn != MONCHAT) else [retro_row(True)]
        api("editMessageReplyMarkup", chat_id=chn, message_id=mid, reply_markup={"inline_keyboard": kb})
    elif p[0] == "xa":
        wid = int(p[1]); ok = p[2] == "1"; mm = msgs_load(); rec = mm.get("w%d" % wid) or {}; V = rec.get("v")
        if not V or not LRN or not LRN.enabled(): api("answerCallbackQuery", callback_query_id=cid, text="Обучение выключено или пост устарел"); return
        if V.get("ans") is not None: api("answerCallbackQuery", callback_query_id=cid, text="Ответ уже записан"); return
        try: LRN.record(V, 1 if ok else 0, wid, mid)
        except Exception as e: log("learn record: %s" % e); api("answerCallbackQuery", callback_query_id=cid, text="Не удалось записать"); return
        V["ans"] = 1 if ok else 0; mm["w%d" % wid] = rec; msgs_save(mm)
        api("answerCallbackQuery", callback_query_id=cid, text="Записал: %s" % ("согласен" if ok else "не согласен"))
        api("editMessageReplyMarkup", chat_id=CHAT, message_id=mid, reply_markup={"inline_keyboard": watch_buttons(wid, rec.get("kind", "update"), V)})
    elif p[0] == "al":
        on = p[1] == "1"; inbox({"type": "alerts", "on": on}); api("answerCallbackQuery", callback_query_id=cid, text="Включаю алерты…" if on else "Отключаю алерты…")
    elif p[0] == "mt":
        h = float(p[1]); inbox({"type": "mode", "mode": "monitor", "hours": h or None}); api("answerCallbackQuery", callback_query_id=cid, text="Монитор включается")
    elif p[0] == "st":
        api("answerCallbackQuery", callback_query_id=cid, text="Собираю данные…")
        try: status_card(msg)
        except Exception as e: log("status card: %s" % e)
    elif p[0] == "ol":
        api("answerCallbackQuery", callback_query_id=cid); txt, kb = orders_list()
        try: api("editMessageText", chat_id=CHAT, message_id=mid, text=txt, reply_markup={"inline_keyboard": kb})
        except Exception as e: log("orders list edit: %s" % e)
    elif p[0] == "oc":
        oid = int(p[1]); api("answerCallbackQuery", callback_query_id=cid); o = load_order(oid)
        if not o or o.get("status") != "pending": txt, kb = orders_list(); api("editMessageText", chat_id=CHAT, message_id=mid, text="Ордер #%d уже не активен.\n\n%s" % (oid, txt), reply_markup={"inline_keyboard": kb}); return
        rows = [[{"text": REASONS[i][0], "callback_data": "oq:%d:%s" % (oid, REASONS[i][1])}, {"text": REASONS[i + 1][0], "callback_data": "oq:%d:%s" % (oid, REASONS[i + 1][1])}] for i in range(0, len(REASONS), 2)]
        rows.append([{"text": "↩ назад к списку", "callback_data": "ol"}])
        api("editMessageText", chat_id=CHAT, message_id=mid, text="Отменить ордер #%d %s %s. Причина отмены:" % (oid, o["sym"], o["side"].upper()), reply_markup={"inline_keyboard": rows})
    elif p[0] == "oq":
        oid = int(p[1]); code = p[2]
        if code == "other":
            pending_text.clear(); pending_text["oid"] = oid; api("answerCallbackQuery", callback_query_id=cid)
            api("sendMessage", chat_id=CHAT, text="✍️ Причина отмены ордера %d: напишите одним сообщением (или /cancel, чтобы вернуться)." % oid, reply_markup={"force_reply": True, "input_field_placeholder": "причина"})
        else:
            pending_text.clear(); inbox({"type": "reject", "id": oid, "code": code}); api("answerCallbackQuery", callback_query_id=cid, text="Отменяю: %s" % REASON_RU.get(code, code))
            api("editMessageText", chat_id=CHAT, message_id=mid, text="⏳ Отменяю ордер #%d (%s)… Через несколько секунд нажмите «Обновить»." % (oid, REASON_RU.get(code, code)), reply_markup={"inline_keyboard": [[{"text": "🔄 Обновить список", "callback_data": "ol"}]]})
    elif p[0] == "wa":
        wid = int(p[1]); inbox({"type": "w_follow", "wid": wid}); api("answerCallbackQuery", callback_query_id=cid, text="Слежу"); edit_watch(wid, "⏳ Принято…")
    elif p[0] == "wc":
        wid = int(p[1]); inbox({"type": "w_continue", "wid": wid}); api("answerCallbackQuery", callback_query_id=cid, text="Продолжаю"); edit_watch(wid, "⏳ Принято…")
    elif p[0] == "ws":
        wid = int(p[1]); inbox({"type": "w_stop", "wid": wid}); api("answerCallbackQuery", callback_query_id=cid, text="Перестаю следить"); edit_watch(wid, "⏳ Останавливаю…")
    elif p[0] == "wr":
        wid = int(p[1]); api("answerCallbackQuery", callback_query_id=cid)
        rows = [[{"text": REASONS[i][0], "callback_data": "wrr:%d:%s" % (wid, REASONS[i][1])}, {"text": REASONS[i + 1][0], "callback_data": "wrr:%d:%s" % (wid, REASONS[i + 1][1])}] for i in range(0, len(REASONS), 2)]
        rows.append([{"text": "↩ назад", "callback_data": "wrr:%d:back" % wid}]); api("editMessageReplyMarkup", chat_id=CHAT, message_id=mid, reply_markup={"inline_keyboard": rows})
    elif p[0] == "wrr":
        wid = int(p[1]); code = p[2]; w = watch_get(wid); kind = (msgs_load().get("w%d" % wid) or {}).get("kind", "alert")
        if code == "back":
            pending_text.clear(); api("answerCallbackQuery", callback_query_id=cid); api("editMessageReplyMarkup", chat_id=CHAT, message_id=mid, reply_markup={"inline_keyboard": watch_buttons(wid, kind)})
        elif code == "other":
            pending_text.clear(); pending_text["wid"] = wid; api("answerCallbackQuery", callback_query_id=cid)
            api("sendMessage", chat_id=CHAT, text="✍️ Причина по слежению %d: напишите одним сообщением (или /cancel, чтобы вернуться к кнопкам)." % wid, reply_markup={"force_reply": True, "input_field_placeholder": "причина"})
        else:
            pending_text.clear(); inbox({"type": "w_reject", "wid": wid, "code": code}); api("answerCallbackQuery", callback_query_id=cid, text="Записал: %s" % REASON_RU.get(code, code)); edit_watch(wid, "⏳ Отклоняю (%s)…" % REASON_RU.get(code, code))
    elif p[0] == "wp":
        wid = int(p[1]); w = watch_get(wid)
        if not w: api("answerCallbackQuery", callback_query_id=cid, text="слежение уже не актуально"); return
        api("answerCallbackQuery", callback_query_id=cid)
        api("editMessageReplyMarkup", chat_id=CHAT, message_id=mid, reply_markup={"inline_keyboard": setup_menu(w, wid)})
    elif p[0] == "wps":
        wid = int(p[1]); api("answerCallbackQuery", callback_query_id=cid)
        api("editMessageReplyMarkup", chat_id=CHAT, message_id=mid, reply_markup={"inline_keyboard": entry_menu(wid, p[2])})
    elif p[0] == "wpb":
        wid = int(p[1]); api("answerCallbackQuery", callback_query_id=cid); api("editMessageReplyMarkup", chat_id=CHAT, message_id=mid, reply_markup={"inline_keyboard": watch_buttons(wid, "update")})
    elif p[0] == "wpe":
        wid = int(p[1]); setup, entry = (p[2], p[3]) if len(p) >= 4 else ("b", p[2]); w = watch_get(wid)     # старый формат: wpe:wid:entry = отбой
        opts, err = target_options(w, entry, setup) if w else ([], "слежение уже не актуально")
        if err: api("answerCallbackQuery", callback_query_id=cid, text=err, show_alert="true"); return
        api("answerCallbackQuery", callback_query_id=cid)
        rows = [[{"text": lab, "callback_data": "wpt:%d:%s:%s:%s" % (wid, setup, entry, code)}] for lab, code in opts if code != "x"] + [[{"text": lab, "callback_data": "wpe:%d:%s:%s" % (wid, setup, entry)}] for lab, code in opts if code == "x"]
        rows.append([{"text": "↩ назад", "callback_data": "wps:%d:%s" % (wid, setup)}]); api("editMessageReplyMarkup", chat_id=CHAT, message_id=mid, reply_markup={"inline_keyboard": rows})
    elif p[0] == "wpt":
        wid = int(p[1]); setup, entry, tgt = (p[2], p[3], p[4]) if len(p) >= 5 else ("b", p[2], p[3])     # старый формат: wpt:wid:entry:target = отбой
        inbox({"type": "w_place", "wid": wid, "entry": entry, "target": tgt, "setup": "breakout" if setup == "k" else "bounce"}); api("answerCallbackQuery", callback_query_id=cid, text="Ставлю ордер…")
        edit_watch(wid, "⏳ Ставлю ордер (%s, %s, цель: %s)…" % ("пробой" if setup == "k" else "отбой", {"market": "по рынку", "limit": "лимит", "stop": "стоп-ордер"}.get(entry, entry), tgt))
    elif p[0] == "mb":
        api("answerCallbackQuery", callback_query_id=cid); api("editMessageText", chat_id=CHAT, message_id=mid, text=mode_text(), reply_markup={"inline_keyboard": menu()})
    elif p[0] == "a":
        inbox({"type": "approve", "id": int(p[1])}); api("answerCallbackQuery", callback_query_id=cid, text="Принято, применяю…"); edit_order(int(p[1]), "⏳ Принято, применяю…")
    elif p[0] == "r":
        oid = int(p[1]); api("answerCallbackQuery", callback_query_id=cid)
        rows = [[{"text": REASONS[i][0], "callback_data": "rr:%d:%s" % (oid, REASONS[i][1])}, {"text": REASONS[i + 1][0], "callback_data": "rr:%d:%s" % (oid, REASONS[i + 1][1])}] for i in range(0, len(REASONS), 2)]
        rows.append([{"text": "↩ назад", "callback_data": "rr:%d:back" % oid}])
        api("editMessageReplyMarkup", chat_id=CHAT, message_id=mid, reply_markup={"inline_keyboard": rows})
    elif p[0] == "rr":
        oid = int(p[1]); code = p[2]
        if code == "back":
            pending_text.clear(); api("answerCallbackQuery", callback_query_id=cid); api("editMessageReplyMarkup", chat_id=CHAT, message_id=mid, reply_markup={"inline_keyboard": order_buttons(oid)})
        elif code == "other":
            pending_text["oid"] = oid; api("answerCallbackQuery", callback_query_id=cid)
            api("sendMessage", chat_id=CHAT, text="✍️ Причина по ордеру %d: напишите одним сообщением (или /cancel, чтобы вернуться к кнопкам)." % oid, reply_markup={"force_reply": True, "input_field_placeholder": "причина"})
        else:
            pending_text.clear(); inbox({"type": "reject", "id": oid, "code": code}); api("answerCallbackQuery", callback_query_id=cid, text="Записал: %s" % REASON_RU.get(code, code)); edit_order(oid, "⏳ Отклоняю (%s)…" % REASON_RU.get(code, code))


def _scfg_path():
    return getattr(SH, "CFGF", None) or os.path.join(os.environ.get("POS_DIR", "/opt/trading-bot/positions"), "shadow_cfg.json")


def _scfg_save(c):
    f = _scfg_path()
    try: import shutil; shutil.copy2(f, f + ".bak_tg")
    except Exception: pass
    tmp = f + ".tmp"; json.dump(c, open(tmp, "w", encoding="utf-8"), ensure_ascii=False, indent=1); os.replace(tmp, f)


def exit5m_cmd(raw):      # EXIT5M_V2: цель, БУ, лок и стоп теневых 5m из Telegram (shadow_cfg.json, раздел exit_tf); действует только на новые 5m-тени
    try: c = json.load(open(_scfg_path(), encoding="utf-8"))
    except Exception as e: api("sendMessage", chat_id=CHAT, text="Не могу прочитать настройки: %s" % e); return
    ex = dict(c.get("exit_tf") or {}); cur = ex.get("5m"); KM = {"tp": "tp_r", "цель": "tp_r", "be": "be_r", "бу": "be_r", "lock": "lock_pct", "лок": "lock_pct", "stop": "stop_pct", "стоп": "stop_pct"}
    def line(v):
        if not v: return "5m тени: свои значения выключены, цель, БУ и стоп как у счёта."
        return "5m тени: цель %sR, БУ на %sR, лок %s%% (не выше уровня БУ), стоп %s." % (v.get("tp_r"), v.get("be_r"), v.get("lock_pct"), ("%s%% от входа" % v["stop_pct"]) if v.get("stop_pct") else "по правилу счёта")
    hint = "\nМеняю: /exit5m tp 1.2 be 0.6 lock 0.3 stop 0.6 (можно часть параметров; stop 0 возвращает стоп по правилу счёта). Выключить всё: /exit5m off. Действует на новые 5m-тени, открытые не меняются."
    toks = raw.lower().replace(",", ".").split()[1:]
    if not toks: api("sendMessage", chat_id=CHAT, text=line(cur) + hint); return
    new = dict(cur) if cur else {"tp_r": 1.2, "be_r": 0.6, "lock_pct": 0.2}; off = False; i = 0
    while i < len(toks):
        k = toks[i]
        if k in ("off", "выкл"): off = True; i += 1; continue
        if k in KM and i + 1 < len(toks):
            try: new[KM[k]] = float(toks[i + 1])
            except ValueError: api("sendMessage", chat_id=CHAT, text="Не понял число после «%s». %s" % (k, hint.strip())); return
            i += 2; continue
        api("sendMessage", chat_id=CHAT, text="Не понял «%s». %s" % (k, hint.strip())); return
    if off: ex.pop("5m", None)
    else:
        if new.get("stop_pct") == 0: new.pop("stop_pct", None)
        tp, be, lk, sp = new["tp_r"], new["be_r"], new["lock_pct"], new.get("stop_pct")
        if not (0.3 <= tp <= 5 and 0.1 <= be < tp and 0 <= lk <= 1 and (sp is None or 0.2 <= sp <= 3)):
            api("sendMessage", chat_id=CHAT, text="Значения вне границ: цель 0.3-5R, БУ от 0.1R и меньше цели, лок 0-1%%, стоп 0 или 0.2-3%%. Сейчас: %s\nНичего не менял." % line(cur)); return
        ex["5m"] = {k_: new[k_] for k_ in ("tp_r", "be_r", "lock_pct", "stop_pct") if new.get(k_) is not None}
    c["exit_tf"] = ex
    if not ex: c.pop("exit_tf")
    try: _scfg_save(c)
    except Exception as e: api("sendMessage", chat_id=CHAT, text="Не удалось записать настройки: %s" % e); return
    api("sendMessage", chat_id=CHAT, text="✓ Записал. " + line(ex.get("5m")) + "\nДействует на новые 5m-тени, открытые не меняются.")


def knife5m_cmd(raw):      # KNIFE_V1: фильтр «нож на линии» для 5m из Telegram (shadow_cfg.json, раздел knife)
    try: c = json.load(open(_scfg_path(), encoding="utf-8"))
    except Exception as e: api("sendMessage", chat_id=CHAT, text="Не могу прочитать настройки: %s" % e); return
    kn = dict(c.get("knife") or {}); cur = kn.get("5m") or {}
    def line(v):
        if not v.get("on"): return "Фильтр «нож на линии» для 5m выключен."
        return "Фильтр «нож на линии» для 5m включён: за последние 4 свечи объём не меньше %s× среднего И (закрытие за линией в последних %s свечах ИЛИ прокол линии тенью от %s%%). Такой вход не делается, сделка ведётся вхолостую и в балансы не попадает." % (v.get("vol_x"), v.get("cb_n"), v.get("pierce_pct"))
    def stats():
        try:
            its = [i for i in SH.snapshot() if i.get("knife") and i.get("var") != "B"]; cl = [i for i in its if (i.get("cf") or {}).get("status") == "closed" and (i.get("cf") or {}).get("r_mult") is not None]
            w = sum(1 for i in cl if i["cf"]["r_mult"] > 0); s_ = sum(i["cf"]["r_mult"] for i in cl)
            return "\nОтфильтровано «ножом»: %d, закрыто %d (в плюс %d, сумма %+.2f R). Если сумма отрицательная, фильтр отсекает убытки." % (len(its), len(cl), w, s_)
        except Exception: return ""
    hint = "\nМеняю: /knife5m on | off, vol 2.0 (во сколько раз объём выше среднего), pierce 0.2 (прокол линии, %), n 3 (сколько последних свечей смотреть)."
    toks = raw.lower().replace(",", ".").split()[1:]
    if not toks: api("sendMessage", chat_id=CHAT, text=line(cur) + stats() + hint); return
    new = dict(cur) if cur else {"on": 1, "vol_x": 2.0, "cb_n": 3, "pierce_pct": 0.2}; i = 0
    while i < len(toks):
        k = toks[i]
        if k in ("on", "вкл"): new["on"] = 1; i += 1; continue
        if k in ("off", "выкл"): new["on"] = 0; i += 1; continue
        km = {"vol": "vol_x", "объём": "vol_x", "pierce": "pierce_pct", "прокол": "pierce_pct", "n": "cb_n"}.get(k)
        if km and i + 1 < len(toks):
            try: new[km] = int(float(toks[i + 1])) if km == "cb_n" else float(toks[i + 1])
            except ValueError: api("sendMessage", chat_id=CHAT, text="Не понял число после «%s». %s" % (k, hint.strip())); return
            i += 2; continue
        api("sendMessage", chat_id=CHAT, text="Не понял «%s». %s" % (k, hint.strip())); return
    if not (1.2 <= new["vol_x"] <= 10 and 0 <= new["pierce_pct"] <= 2 and 1 <= new["cb_n"] <= 6):
        api("sendMessage", chat_id=CHAT, text="Значения вне границ: vol 1.2-10, pierce 0-2, n 1-6. Ничего не менял."); return
    kn["5m"] = new; c["knife"] = kn
    try: _scfg_save(c)
    except Exception as e: api("sendMessage", chat_id=CHAT, text="Не удалось записать настройки: %s" % e); return
    api("sendMessage", chat_id=CHAT, text="✓ Записал. " + line(new) + "\nДействует на новые входы 5m.")


def on_message(m):
    if m["from"]["id"] != ADMIN: log("ignored message from other user"); return
    raw = (m.get("text") or "").strip(); t = raw.lower()
    if pending_text.get("mw") and raw:
        cap = pending_text["mw"]
        if t.startswith("/cancel"): pending_text.pop("mw", None); api("sendMessage", chat_id=CHAT, text="Число слежений не меняю."); return
        if not t.startswith("/"):
            try: n = int(raw.replace(" ", ""))
            except ValueError: n = 0
            if 1 <= n <= cap: pending_text.pop("mw", None); inbox({"type": "max_watch", "n": n}); api("sendMessage", chat_id=CHAT, text="Ставлю %d слежений…" % n)
            else: api("sendMessage", chat_id=CHAT, text="Нужно целое число от 1 до %d. Введите ещё раз или /cancel." % cap, reply_markup={"force_reply": True, "input_field_placeholder": "число 1-%d" % cap})
            return
    if pending_text.get("wid") and raw and not t.startswith("/"):
        wid = pending_text.pop("wid"); inbox({"type": "w_reject", "wid": wid, "code": "other", "text": raw[:300]})
        api("sendMessage", chat_id=CHAT, text="Записал причину: «%s». Отклоняю." % raw[:120]); edit_watch(wid, "⏳ Отклоняю (другое: %s)…" % raw[:80]); return
    if t.startswith("/cancel") and pending_text.get("wid"):
        wid = pending_text.pop("wid"); api("sendMessage", chat_id=CHAT, text="Хорошо, слежение %d по-прежнему ждёт решения." % wid)
        try: api("editMessageReplyMarkup", chat_id=CHAT, message_id=msgs_load()["w%d" % wid]["mid"], reply_markup={"inline_keyboard": watch_buttons(wid, (msgs_load().get("w%d" % wid) or {}).get("kind", "alert"))})
        except Exception as e: log("restore watch buttons: %s" % e)
        return
    if pending_text.get("oid") and raw and not t.startswith("/"):
        oid = pending_text.pop("oid"); inbox({"type": "reject", "id": oid, "code": "other", "text": raw[:300]})
        api("sendMessage", chat_id=CHAT, text="Записал причину: «%s». Отклоняю ордер %d." % (raw[:120], oid)); edit_order(oid, "⏳ Отклоняю (другое: %s)…" % raw[:80]); return
    if t.startswith("/cancel") and pending_text.get("oid"):
        oid = pending_text.pop("oid"); api("sendMessage", chat_id=CHAT, text="Хорошо, ордер %d по-прежнему ждёт решения." % oid)
        try: api("editMessageReplyMarkup", chat_id=CHAT, message_id=msgs_load()[str(oid)]["mid"], reply_markup={"inline_keyboard": order_buttons(oid)})
        except Exception as e: log("restore buttons: %s" % e)
        return
    if t.startswith(("/start", "/mode", "/menu")): api("sendMessage", chat_id=CHAT, text=mode_text(), reply_markup={"inline_keyboard": menu()})
    elif t.startswith("/regime"):
        try:
            st = RG.update(force=True) if RG else None; d = (st or {}).get("detail") or {}
            api("sendMessage", chat_id=CHAT, text=(RG.line(None, st) + "\nBTC 1h: EMA20/50/200 = %s, наклон 24 ч %+.1f ATR, ход за 72 ч %+.1f%%, ADX %s; бычьих факторов %s, медвежьих %s из 6. Режим держится с %s." % (d.get("ema"), d.get("slope24_atr", 0), d.get("ret72", 0), d.get("adx"), d.get("bull"), d.get("bear"), hhmm(st.get("since", 0))) if st else "Режим рынка пока не определён."))
        except Exception as e: api("sendMessage", chat_id=CHAT, text="Режим рынка: ошибка расчёта (%s)" % e)
    elif t.startswith(("/learn", "/corr")):
        api("sendMessage", chat_id=CHAT, text=(RV.summary(LRN) if RV else "Самообучение недоступно."))
    elif t.startswith("/tf"): tf_picker()
    elif t.startswith("/shadow"): api("sendMessage", chat_id=CHAT, text=(SH.summary_text(hms) if SH else "Теневые позиции недоступны."))
    elif t.startswith("/alerts"):
        on = bool(mode_state().get("alerts_off")); inbox({"type": "alerts", "on": on})
        api("sendMessage", chat_id=CHAT, text="Включаю алерты…" if on else "Отключаю алерты…")
    elif t.startswith(("/orders", "/ordera")): txt, kb = orders_list(); api("sendMessage", chat_id=CHAT, text=txt, reply_markup={"inline_keyboard": kb})
    elif t.startswith(("/status", "/balance")): status_card()
    elif t.startswith("/exit5m"): exit5m_cmd(raw)
    elif t.startswith("/knife5m"): knife5m_cmd(raw)
    else: api("sendMessage", chat_id=CHAT, text="Команды: /mode (режим), /tf (таймфрейм сканера), /alerts (алерты вкл/выкл), /status (состояние), /orders (ордера и отмена), /exit5m (цель, БУ, лок, стоп теней 5m), /knife5m (фильтр «нож на линии» для 5m).")


# ---------- Живая карточка счёта в канале TG_CHAT_LIVE (картинка редко, подпись часто) ----------
LIVEF = os.path.join(D, "tg_live.json"); LIVECFG = os.path.join(D, "tg_live_cfg.json")


def live_cfg():
    c = {"enabled": True, "tick": 5, "snap": 30, "img": 60, "img_min": 15, "heartbeat": 30}
    c.update(jload(LIVECFG, {})); return c


def tg_try(method, fields, files=None):
    """Вызов Telegram без исключений: (True, ответ) | ("wait", секунды) | ("gone", текст) | (False, текст)."""
    import urllib.error
    try: return True, T._post(method, fields, files)
    except urllib.error.HTTPError as e:
        try: j = json.loads(e.read().decode("utf-8", "replace"))
        except Exception: j = {}
        desc = str(j.get("description", e)); ra = (j.get("parameters") or {}).get("retry_after")
        if "not modified" in desc: return True, {}
        if ra: return "wait", int(ra)
        if "not found" in desc or "MESSAGE_ID_INVALID" in desc or "can't be edited" in desc: return "gone", desc
        return False, desc
    except Exception as e: return False, str(e)


def live_prices(syms):
    """Последние цены одним запросом к Binance (по парам открытых позиций)."""
    import urllib.request, urllib.parse
    syms = sorted(set(syms))
    if not syms: return {}
    q = urllib.parse.quote(json.dumps(syms, separators=(",", ":")))
    r = json.load(urllib.request.urlopen("https://data-api.binance.vision/api/v3/ticker/price?symbols=" + q, timeout=10))
    return {x["symbol"]: float(x["price"]) for x in r}


def live_calc(sn, px):
    """PnL открытых позиций по свежей цене: линейная поправка к значению снимка (pnl% зависит от цены линейно)."""
    a = sn["account"]; rows = []; dsum = 0.0
    for p in sn.get("open", []):
        side = 1 if p["side"] == "long" else -1; rem = p.get("rem", 1.0); cur = px.get(p["sym"], p["px"])
        u = p["unreal_pct"] + rem * side * 100 * (cur - p["px"]) / p["entry"]; ud = p["stake"] * u / 100
        dsum += ud - p["unreal_usd"]
        rows.append({"sym": str(p["sym"]).replace("USDT", ""), "side": p["side"].upper(), "pct": u, "usd": ud, "be": bool(p.get("armed")), "part": rem < 0.999})
    return a["equity"] + dsum, a["unreal"] + dsum, rows


def live_body(sn, eq, unreal, rows):
    a = sn["account"]; chg = eq - a["start"]; orders = jload(ORDF, [])
    pend = sum(1 for o in orders if o.get("status") == "pending"); prop = sum(1 for o in orders if o.get("status") == "proposed")
    L = ["💼 «%s» · %s" % (ACCT, MODE_RU.get(mode_state().get("mode", "auto"), "")),
         "%.2f $  %s $ (%s)" % (eq, sg(chg), sg(chg / a["start"] * 100, 2, "%")),
         "Нереализ. %s $ · в марже %.2f $ · доступно %.2f $" % (sg(unreal), a["open_margin"], a["free"]),
         "Ордеров ждут: %d%s · позиций: %d" % (pend, (" (на решении %d)" % prop) if prop else "", len(rows))]
    for r in rows[:8]:
        L.append("· %s %s %s · %s $%s%s" % (r["sym"], r["side"], sg(r["pct"], 2, "%"), sg(r["usd"]), " · БУ" if r["be"] else "", " · часть закрыта" if r["part"] else ""))
    return "\n".join(L)[:960]


def live_loop():
    chat = ENV.get("TG_CHAT_LIVE")
    if not chat: log("live: TG_CHAT_LIVE не задан, живая карточка выключена"); return
    log("live: старт, канал %s" % chat)
    st = jload(LIVEF, {}); sn = None; sn_t = 0.0; last_body = None; last_edit = 0.0; last_img = 0.0; last_sig = None; wait_until = 0.0; fails = 0
    while True:
        try:
            c = live_cfg(); time.sleep(max(2, c["tick"])); now = time.time()
            if not c["enabled"] or now < wait_until: continue
            if sn is None or now - sn_t >= c["snap"]:
                try: sn = fetch_snapshot(); sn_t = now
                except Exception as e:
                    log("live: снимок не получен: %s" % e)
                    if sn is None: continue
            try: px = live_prices([p["sym"] for p in sn.get("open", [])])
            except Exception as e: log("live: цены не получены: %s" % e); px = {}
            eq, unreal, rows = live_calc(sn, px); body = live_body(sn, eq, unreal, rows)
            stale = int(now - sn_t); stamp = datetime.now(T._tz()).strftime("%H:%M:%S") + ((" ⚠️ данные счёта %d с назад" % stale) if stale > 3 * c["snap"] else "")
            cap = "🕒 %s\n%s" % (stamp, body); mid = st.get("mid")
            sig = (tuple(sorted((p["sym"], p["side"]) for p in sn.get("open", []))), tuple(sorted(o["id"] for o in jload(ORDF, []) if o.get("status") in ("pending", "proposed"))), mode_state().get("mode"))
            res = None
            if not mid or (sig != last_sig and now - last_img >= c["img_min"]) or now - last_img >= c["img"]:
                d = status_data(sn); png = T.render_status(d)
                if not mid: res = tg_try("sendPhoto", {"chat_id": chat, "caption": cap}, {"photo": ("status.png", png, "image/png")})
                else: res = tg_try("editMessageMedia", {"chat_id": chat, "message_id": mid, "media": json.dumps({"type": "photo", "media": "attach://photo", "caption": cap}, ensure_ascii=False)}, {"photo": ("status.png", png, "image/png")})
                if res[0] is True:
                    if not mid: st["mid"] = res[1]["result"]["message_id"]; json.dump(st, open(LIVEF, "w"))
                    last_img = now; last_edit = now; last_body = body; last_sig = sig
            elif body != last_body or now - last_edit >= c["heartbeat"]:
                res = tg_try("editMessageCaption", {"chat_id": chat, "message_id": mid, "caption": cap})
                if res[0] is True: last_edit = now; last_body = body
            if res is None: continue
            if res[0] is True: fails = 0
            elif res[0] == "wait": wait_until = time.time() + res[1] + 1; log("live: лимит Telegram, пауза %d с" % (res[1] + 1))
            elif res[0] == "gone": log("live: сообщение недоступно (%s), создам заново" % res[1]); st.pop("mid", None); json.dump(st, open(LIVEF, "w")); last_img = 0.0
            else:
                fails += 1; wait_until = time.time() + min(60, 5 * fails); log("live: ошибка Telegram: %s" % str(res[1])[:200])
        except Exception: log("live error: " + traceback.format_exc()[-500:]); time.sleep(10)


# ---------- Карточка «Радар» в канале «Монитор»: все пары сканера по близости к сигналу (одно сообщение, правится, закреплено) ----------
RADARF = os.path.join(D, "radar_state.json"); RADARM = os.path.join(D, "tg_radar.json")


def radar_text():
    """Данные по каналам пар пишет chan_orders (radar_state.json: ATR, линии на последней закрытой свече). Цена живая (один запрос к Binance), RSI 5m альта и BTC 1m считаются теми же функциями, что и в мнении бота (tg_express._rsi5_cond / _rsi5_brk, tg_btc1m.gate)."""
    st = jload(RADARF, {}); rows = st.get("rows") or {}
    if not rows or not X: return None
    rtf = st.get("tf") or "5m"
    if rtf != cur_tf(): return "📡 Радар: жду данные сканера по таймфрейму %s (пересчёт после смены таймфрейма, около минуты)." % TFRU.get(cur_tf(), cur_tf())
    blk = X.btc_blocks(rtf) if hasattr(X, "btc_blocks") else True     # на 1h/4h/1d BTC 1m не блокирует вход (справочно)
    px = {}
    try: px = live_prices([k + "USDT" for k in rows])
    except Exception as e: log("radar: цены не получены: %s" % e)
    bg = {}
    if B1:
        for sd in ("short", "long"):
            for sp in ("bounce", "breakout"):
                try: bg[(sd, sp)] = B1.gate(sd, sp, save=False)
                except Exception: bg[(sd, sp)] = None
    cand = []; n_no = 0; n_narrow = 0
    for sym, r in rows.items():
        try:
            a = float(r.get("atr") or 0); R = r.get("Rn") or r.get("R"); S = r.get("Sn") or r.get("S")
            if not r.get("ctype") or R is None or S is None or a <= 0: n_no += 1; continue
            if R - S < 1.5 * a: n_narrow += 1; continue
            p = px.get(sym + "USDT") or float(r["c"]); du = (R - p) / a; dd = (p - S) / a; up = du <= dd; d = du if up else dd
            sb = "short" if up else "long"; sk = "long" if up else "short"
            r5 = X._rsi5({"last": {"t": r["t"], "c": r["c"]}}, jload(klf(sym, rtf), []))
            cb = X._rsi5_cond(sb, r5) if r5 is not None else None; ck = X._rsi5_brk(sk, r5) if r5 is not None else None
            gb = bg.get((sb, "bounce")); gk = bg.get((sk, "breakout"))
            okb = bool(cb and cb[0]) and (gb is None or not blk or bool(gb["ok"])); okk = bool(ck and ck[0]) and (gk is None or not blk or bool(gk["ok"]))
            cand.append(dict(sym=sym, up=up, d=d, r5=r5, sb=sb, sk=sk, okb=okb, okk=okk, cb=cb, ck=ck, gb=gb, gk=gk))
        except Exception as e: log("radar %s: %s" % (sym, e))

    def fmt(c, ok):
        ln = "верх." if c["up"] else "ниж."; rs = ("%.0f" % c["r5"]) if c["r5"] is not None else "-"
        pos_ = ("%.1f ATR до %s линии" % (c["d"], ln)) if c["d"] >= 0 else ("за %s линией на %.1f ATR" % (ln, -c["d"]))
        s_ = "%s %s %s · RSI %s %s" % (c["sym"], "↑" if c["up"] else "↓", pos_, rtf, rs)
        if ok:
            rgm = ((RG.snap() or {}).get("regime") if RG else None)
            agn = (c["sk"] == "long" and rgm == "down") or (c["sk"] == "short" and rgm == "up")
            o = (["%s отбой" % c["sb"].upper()] if c["okb"] else []) + (["%s пробой%s" % (c["sk"].upper(), " (против режима: нужна свеча с телом от 60%)" if agn else "")] if c["okk"] else [])
            return s_ + " → " + ", ".join(o)
        cond, g = (c["cb"], c["gb"]) if c["d"] >= 0 else (c["ck"], c["gk"])
        if cond is None: why = "нет данных RSI"
        elif not cond[0]: why = cond[2].split(": ", 1)[-1][:60]
        elif g is not None and blk and not g["ok"]: why = "BTC 1m: " + g["bad"].split(": ", 1)[-1][:45]
        else: why = "условия не сошлись"
        return s_ + " ✗ " + why.replace("RSI 5m", "RSI " + rtf)
    NEAR = 1.0
    ready = sorted([c for c in cand if -NEAR <= c["d"] <= NEAR and (c["okb"] or c["okk"])], key=lambda c: abs(c["d"]))
    coming = sorted([c for c in cand if NEAR < c["d"] <= 3.0 and c["okb"]], key=lambda c: c["d"])
    stuck = sorted([c for c in cand if -NEAR <= c["d"] <= NEAR and not (c["okb"] or c["okk"])], key=lambda c: abs(c["d"]))
    mk = lambda g: "-" if g is None else ("✅" if g["ok"] else "⛔")
    sn = (bg.get(("short", "bounce")) or {}).get("snap") or {}
    L = ["📡 Радар · %s%s · пар %d, с каналом %d" % ((TFRU[rtf] + " · ") if rtf != "5m" else "", datetime.now(T._tz()).strftime("%H:%M"), len(rows), len(cand) + n_narrow)]
    try: fl = RG.factors() if RG else ""   # порядок «Радара»: сначала глобальные условия: 6 факторов режима, затем BTC 1m, затем группы пар
    except Exception: fl = ""
    if fl: L.append(fl)
    if sn: L.append("₿ BTC 1m RSI %.0f · отбой: SHORT %s LONG %s · пробой: SHORT %s LONG %s" % (sn["rsi"], mk(bg.get(("short", "bounce"))), mk(bg.get(("long", "bounce"))), mk(bg.get(("short", "breakout"))), mk(bg.get(("long", "breakout")))))
    if time.time() * 1000 - float(st.get("t") or 0) > 900000: L.append("⚠️ данные сканера старше 15 минут")
    L.append("")
    if ready: L.append("🟢 У линии, условия есть:"); L += [fmt(c, True) for c in ready[:10]]; L.append("")
    if coming: L.append("🟡 Условия есть, цена идёт к линии:"); L += [fmt(c, True) for c in coming[:8]]; L.append("")
    if stuck: L.append("👀 У линии, условия не выполнены:"); L += [fmt(c, False) for c in stuck[:10]]; L.append("")
    if not (ready or coming or stuck): L.append("Сейчас нет пар ближе 1 ATR к линии.")
    L.append("Остальных пар: %d (далеко от линий), без канала или узкий канал: %d. Посты «ждём» идут сюда без звука." % (len(cand) - len(ready) - len(coming) - len(stuck), n_no + n_narrow))
    return "\n".join(L)[:4000]


def radar_loop():
    time.sleep(45); st = jload(RADARM, {}); last = None; wait_until = 0.0; fails = 0
    while True:
        try:
            time.sleep(max(20, float(route_cfg().get("radar_tick", 45)))); now = time.time()
            if not mon_on() or now < wait_until: continue
            txt = radar_text()
            if not txt or txt == last: continue
            mid = st.get("mid")
            if not mid: res = tg_try("sendMessage", {"chat_id": MONCHAT, "text": txt, "disable_notification": "true"})
            else: res = tg_try("editMessageText", {"chat_id": MONCHAT, "message_id": mid, "text": txt})
            if res[0] is True:
                fails = 0; last = txt
                if not mid:
                    st["mid"] = res[1]["result"]["message_id"]; json.dump(st, open(RADARM, "w"))
                    tg_try("pinChatMessage", {"chat_id": MONCHAT, "message_id": st["mid"], "disable_notification": "true"})
            elif res[0] == "wait": wait_until = time.time() + res[1] + 1; log("radar: лимит Telegram, пауза %d с" % (res[1] + 1))
            elif res[0] == "gone": log("radar: сообщение недоступно (%s), создам заново" % res[1]); st.pop("mid", None); json.dump(st, open(RADARM, "w"))
            else: fails += 1; wait_until = time.time() + min(120, 10 * fails); log("radar: ошибка Telegram: %s" % str(res[1])[:200])
        except Exception: log("radar error: " + traceback.format_exc()[-500:]); time.sleep(15)


# ---------- Журнал позиций в канале TG_CHAT_LIVE: по сообщению с графиком на позицию (открыта -> правится при событиях и закрытии) ----------
JRNF = os.path.join(D, "tg_journal.json")


def journal_kl(sym, t_in):
    import urllib.request
    return json.load(urllib.request.urlopen("https://data-api.binance.vision/api/v3/klines?symbol=%s&interval=5m&startTime=%d&limit=500" % (sym, max(0, int(t_in) - 60 * T.BAR_MS)), timeout=15))


LINK_BTN = [True]      # False, если Telegram отверг кнопку-ссылку (BUTTON_URL_INVALID): дальше без кнопки, только текст


def rec_post(p):
    """Пост с рекомендацией открыть эту позицию (основной чат): из tg_posts.jsonl по src_watch ордера. Предпочитаем пост с мнением «заходить» (call=enter), поставленный не позже ордера (+3 мин); иначе последний пост слежения до ордера, иначе первый."""
    try:
        o = next((x for x in jload(ORDF, []) if x.get("id") == p.get("order_id")), None) or {}
        wid = o.get("src_watch")
        if wid is None: return None
        lim = int(o.get("approved_t") or o.get("placed_t") or 0) + 180000
        ps = []
        for ln in open(POSTSF, encoding="utf-8"):
            try: r = json.loads(ln)
            except Exception: continue
            if r.get("wid") == wid and r.get("mid") and int(r["mid"]) < MON_OFF: ps.append(r)
        if not ps: return None
        ent = [r for r in ps if (r.get("v") or {}).get("call") == "enter" and r.get("ts", 0) <= lim]
        bef = [r for r in ps if r.get("ts", 0) <= lim]
        r = (ent or bef or ps)[-1] if (ent or bef) else ps[0]
        return {"mid": r["mid"], "ts": r.get("ts", 0), "enter": bool(ent)}
    except Exception: return None


def post_link(mid):
    """Ссылка на сообщение основного чата. Для канала/супергруппы (id -100...) обычная t.me/c; для личного чата с ботом web-ссылок нет, пробуем tg://openmessage (работает не везде)."""
    if CHAT.startswith("-100"): return "https://t.me/c/%s/%s" % (CHAT[4:], mid)
    bot = str(ENV.get("TG_TOKEN") or "").split(":")[0]
    return ("tg://openmessage?user_id=%s&message_id=%s" % (bot, mid)) if bot.isdigit() else None


def journal_caption(p, last_px=None, rec=None):
    side = 1 if p["side"] == "long" else -1; cl = p.get("status") == "closed" and p.get("t_out"); sym = str(p["sym"]).replace("USDT", "")
    rule = T.RULE_RU.get(p.get("rule"), p.get("rule") or "")
    if cl:
        pnl = float(p.get("pnl_usd", 0) or 0); ic = "✅" if pnl > 0 else ("❌" if pnl < 0 else "⚪"); mins = int((p["t_out"] - p["t_in"]) / 60000)
        L = ["%s #%s %s %s · закрыта %s · %s" % (ic, p["id"], sym, p["side"].upper(), hms(p["t_out"]), ("%d ч %d мин" % (mins // 60, mins % 60)) if mins >= 60 else ("%d мин" % mins)),
             "вход %s → выход %s · %s" % (T.fmt_px(p["entry"]), T.fmt_px(p["exit"]), T.POS_REASON_RU.get(p.get("reason"), p.get("reason", ""))),
             "net %s · %s $ · %s R" % (sg(p.get("net_pct", 0), 2, "%"), sg(pnl, 3), sg(p.get("r_mult", 0), 2)),
             "ход в плюс до %s, против до -%s" % (sg(p.get("mfe_pct", 0), 2, "%"), "%.2f%%" % abs(p.get("mae_pct", 0)))]
    else:
        L = ["🟢 #%s %s %s · открыта %s" % (p["id"], sym, p["side"].upper(), hms(p["t_in"])),
             "вход %s · стоп %s · цель %s" % (T.fmt_px(p["entry"]), T.fmt_px(p["stop"]), T.fmt_px(p["tp"]) if p.get("tp") is not None else "—"),
             "ставка %.0f $ · плечо %d× · БУ: %s%s" % (p.get("stake", 0), p.get("lev", 5), "да" if p.get("armed") else "нет", " · часть закрыта" if p.get("rem", 1) < 0.999 else "")]
        if last_px: L.append("цена %s · %s до комиссий" % (T.fmt_px(last_px), sg(side * (last_px / p["entry"] - 1) * 100, 2, "%")))
    if rule: L.append(rule)
    if rec: L.append("🔗 Рекомендация бота: пост %s в чате «Алерты и слежение»" % hhmm(rec["ts"]))
    return "\n".join(L)[:1000]


def journal_loop():
    chat = ENV.get("TG_CHAT_LIVE")
    if not chat: return
    log("journal: старт, канал %s" % chat)
    j = jload(JRNF, None); first = j is None
    if first: j = {"posts": {}}
    wait_until = 0.0; fails = 0
    while True:
        try:
            time.sleep(10); c = live_cfg(); now = time.time()
            if not c.get("journal", True) or now < wait_until: continue
            ps = sorted(jload(POSF, []), key=lambda x: x["id"])
            if first:      # при первом запуске закрытые не выкладываем (иначе 200+ сообщений); открытые выкладываются
                for p in ps:
                    if p.get("status") == "closed": j["posts"][str(p["id"])] = {"state": "skip"}
                first = False; json.dump(j, open(JRNF, "w"))
            lv = jload(LIVEF, {})
            if lv.get("mid") and j.get("pinned") != lv["mid"] and c.get("pin", True):      # один раз закрепляем живую карточку
                r = tg_try("pinChatMessage", {"chat_id": chat, "message_id": lv["mid"], "disable_notification": "true"})
                j["pinned"] = lv["mid"]; json.dump(j, open(JRNF, "w")); log("journal: закрепление карточки: %s" % (r[0],))
            done = 0
            for p in ps:
                if done >= 2: break
                key = str(p["id"]); rec = j["posts"].get(key) or {}
                if rec.get("state") == "skip": continue
                closed = p.get("status") == "closed" and p.get("t_out")
                sig = [bool(closed), bool(p.get("armed")), round(p.get("rem", 1.0), 3), p.get("stop")]
                if rec.get("mid") and rec.get("sig") == sig and (closed or now - rec.get("t", 0) < c.get("jr_refresh", 300)): continue
                try:
                    kl = journal_kl(p["sym"], p["t_in"]); png = T.render_position(p, kl, chan=((next((o for o in jload(ORDF, []) if o.get("id") == p.get("order_id")), None) or {}).get("chan")))
                except Exception as e:
                    log("journal: график #%s не построен: %s" % (key, e)); rec["t"] = now; j["posts"][key] = rec; continue
                rp = rec_post(p); cap = journal_caption(p, float(kl[-1][4]) if kl else None, rp)
                lk = post_link(rp["mid"]) if rp else None; mk = {"reply_markup": json.dumps({"inline_keyboard": [[{"text": "🔗 К рекомендации", "url": lk}]]})} if (lk and LINK_BTN[0]) else {}
                for _try in (0, 1):
                    if rec.get("mid"): res = tg_try("editMessageMedia", dict({"chat_id": chat, "message_id": rec["mid"], "media": json.dumps({"type": "photo", "media": "attach://photo", "caption": cap}, ensure_ascii=False)}, **mk), {"photo": ("trade.png", png, "image/png")})
                    else: res = tg_try("sendPhoto", dict({"chat_id": chat, "caption": cap, "disable_notification": "true"}, **mk), {"photo": ("trade.png", png, "image/png")})
                    if res[0] is False and mk and "BUTTON" in str(res[1]).upper():
                        LINK_BTN[0] = False; mk = {}; log("journal: кнопка-ссылка отвергнута (%s), дальше без кнопки" % str(res[1])[:120]); continue
                    break
                if res[0] is True:
                    if not rec.get("mid"): rec["mid"] = res[1]["result"]["message_id"]
                    rec["sig"] = sig; rec["t"] = now; j["posts"][key] = rec; json.dump(j, open(JRNF, "w")); done += 1; fails = 0
                elif res[0] == "wait": wait_until = time.time() + res[1] + 1; log("journal: лимит Telegram, пауза %d с" % (res[1] + 1)); break
                elif res[0] == "gone": log("journal: сообщение #%s недоступно, пересоздаю" % key); rec.pop("mid", None); j["posts"][key] = rec
                else: fails += 1; wait_until = time.time() + min(60, 5 * fails); log("journal: ошибка Telegram: %s" % str(res[1])[:200]); break
        except Exception: log("journal error: " + traceback.format_exc()[-500:]); time.sleep(10)


# ---------- Тени: канал TG_CHAT_SHADOW (все события теневых сделок идут только сюда, остальные ленты не затрагиваются; tg_shadow.py) ----------
_SHW = [0.0]


def shadow_link(it):
    try:
        mid = it.get("mid")
        if not mid: return None
        ch = str(kchat(mid))
        return ("пост https://t.me/c/%s/%s" % (ch[4:], rmid(mid))) if ch.startswith("-100") else None
    except Exception: return None


def _shc(method, fields, files=None):
    r = tg_try(method, fields, files)
    if r[0] == "wait": _SHW[0] = time.time() + r[1] + 1
    elif r[0] is False: _SHW[0] = time.time() + 30; log("shadow: ошибка Telegram: %s" % str(r[1])[:200])
    return r


def shadow_kl(sym, t_in, tf):
    """Свечи графика тени на таймфрейме сигнала (5m, 15m, 1h, 4h, 1d); возвращает (свечи, размер свечи мс)."""
    import urllib.request
    tf = tf if tf in ("5m", "15m", "1h", "4h", "1d") else "5m"; bar = T.TFMS.get(tf, 300000)
    return json.load(urllib.request.urlopen("https://data-api.binance.vision/api/v3/klines?symbol=%s&interval=%s&startTime=%d&limit=500" % (sym, tf, max(0, int(t_in) - 60 * bar)), timeout=15)), bar


def _mid_of(r):
    try: return r[1]["result"]["message_id"]
    except Exception: return None


def shadow_tg_step(chat, n_max=4):
    """Один проход: по каждой тени (А) текст сигнала и проверки входа, правится по ходу; (Б) график позиции с событиями, правится; (В) разбор итога отдельным сообщением со звуком."""
    shadow_menu_ensure(chat)
    n = 0
    for it in sorted(SH.snapshot(), key=lambda x: x["id"]):
        if n >= n_max or time.time() < _SHW[0]: break
        if it["status"] == "taken" or (it.get("var") == "B" and not SH.cfg().get("b_post")): continue      # вариант B: только статистика и страница
        iid = it["id"]; m = SH.msg_get(iid)
        if m.get("skip"): continue
        now = time.time(); st = it["status"]; ta = SH.text_gate(it, hms, shadow_link(it))
        if not m.get("a"):
            r = _shc("sendMessage", {"chat_id": chat, "text": ta, "disable_notification": "true", "disable_web_page_preview": "true"})
            if r[0] is not True or not _mid_of(r): continue
            SH.msg_set(iid, a=_mid_of(r), a_sig=ta, a_t=now); m = SH.msg_get(iid); n += 1
        elif m.get("a_sig") != ta and now - m.get("a_t", 0) >= 20:
            r = _shc("editMessageText", {"chat_id": chat, "message_id": m["a"], "text": ta, "disable_web_page_preview": "true"})
            if r[0] is True: SH.msg_set(iid, a_sig=ta, a_t=now); n += 1
            elif r[0] == "gone": SH.msg_set(iid, a=None); continue
            m = SH.msg_get(iid)
        p = it.get("p")
        if st in ("open", "closed") and p:
            closed = p.get("status") == "closed"; sig = [closed, bool(p.get("armed")), round(p.get("rem", 1.0), 3), p.get("stop"), len(it.get("ev") or [])]
            if m.get("b_sig") != sig or (not closed and now - m.get("b_t", 0) >= 300):
                try:
                    kl, bar = shadow_kl(p["sym"], p["t_in"], it.get("tf")); ob = T.BAR_MS; T.BAR_MS = bar
                    try: png = T.render_position(p, kl, chan=it.get("chan"))
                    finally: T.BAR_MS = ob
                    cap = SH.caption(it, hms, float(kl[-1][4]) if kl else None)
                except Exception as e:
                    fl = int(m.get("b_fail", 0)) + 1; log("shadow: график #%s не построен (%d): %s" % (iid, fl, e)); SH.msg_set(iid, b_t=now, b_fail=fl, **({"b_sig": sig} if fl >= 3 else {})); m = SH.msg_get(iid); png = None
                if png:
                    files = {"photo": ("trade.png", png, "image/png")}
                    if m.get("b"): r = _shc("editMessageMedia", {"chat_id": chat, "message_id": m["b"], "media": json.dumps({"type": "photo", "media": "attach://photo", "caption": cap}, ensure_ascii=False)}, files)
                    else: r = _shc("sendPhoto", {"chat_id": chat, "caption": cap, "disable_notification": "true"}, files)
                    if r[0] is True: SH.msg_set(iid, b=(m.get("b") or _mid_of(r)), b_sig=sig, b_t=now, b_fail=0); n += 1
                    elif r[0] == "gone": SH.msg_set(iid, b=None)
                    m = SH.msg_get(iid)
        need_c = (st == "closed" and (m.get("b_sig") or [False])[0] is True) or (st == "filtered" and (not it.get("cf") or it["cf"].get("status") == "closed"))
        if need_c and not m.get("c") and n < n_max:
            f = {"chat_id": chat, "text": SH.postmortem(it, hms), "disable_web_page_preview": "true"}; rp = m.get("b") or m.get("a")
            r = _shc("sendMessage", dict(f, reply_to_message_id=rp) if rp else f)
            if r[0] == "gone": r = _shc("sendMessage", f)
            if r[0] is True: SH.msg_set(iid, c=_mid_of(r) or 1); n += 1
    return n


def shadow_menu_ensure(chat):
    """Одно закрепляемое сообщение-меню в канале теней: кнопки таймфрейма и вида сделки, сводка меняется по нажатию."""
    m = SH.msg_get("menu")
    if m.get("mid") or time.time() < _SHW[0]: return
    r = _shc("sendMessage", {"chat_id": chat, "text": SH.stats_text("all", "all"), "reply_markup": json.dumps({"inline_keyboard": SH.menu_keyboard("all", "all")}, ensure_ascii=False), "disable_notification": "true"})
    if r[0] is True and _mid_of(r):
        SH.msg_set("menu", mid=_mid_of(r))
        try: tg_try("pinChatMessage", {"chat_id": chat, "message_id": _mid_of(r), "disable_notification": "true"})
        except Exception as e: log("shadow: закрепить меню не удалось: %s" % e)


def shadow_stats_cb(msg, cid, p):
    """Нажатие в меню статистики теней: shs:<таймфрейм|all>:<all|bl|bs|brk>."""
    tf = p[1] if len(p) > 1 and p[1] in ("all", "5m", "15m", "1h", "4h", "1d") else "all"; kind = p[2] if len(p) > 2 and p[2] in ("all", "bl", "bs", "brk") else "all"
    try: api("answerCallbackQuery", callback_query_id=cid)
    except Exception: pass
    try: api("editMessageText", chat_id=(msg.get("chat") or {}).get("id"), message_id=msg.get("message_id"), text=SH.stats_text(tf, kind), reply_markup={"inline_keyboard": SH.menu_keyboard(tf, kind)})
    except Exception as e: log("shadow stats: %s" % str(e)[:200])


def shadow_note(m):
    """Сообщение пользователя в канале теней (ответ на сообщение тени или текст с #номером) -> shadow_notes.jsonl; бот отвечает тихим подтверждением."""
    try:
        chat = ENV.get("TG_CHAT_SHADOW")
        if not chat or not SH or str((m.get("chat") or {}).get("id")) != str(chat): return
        txt = m.get("text") or m.get("caption") or ""
        if not txt.strip() or txt.startswith("/"): return
        ids = SH.note_add(txt, mid=m.get("message_id"), reply_to=(m.get("reply_to_message") or {}).get("message_id"), t=int((m.get("date") or time.time()) * 1000))
        ack = "📝 Записал" + ((" к тени " + ", ".join("#%s" % t for t in SH.tags(ids))) if ids else " (без привязки к тени: ответьте на сообщение тени или укажите #номер)") + "."
        tg_try("sendMessage", {"chat_id": chat, "text": ack, "reply_to_message_id": m.get("message_id"), "disable_notification": "true"})
    except Exception as e: log("shadow note: %s" % e)


def shadow_tg_loop():
    chat = ENV.get("TG_CHAT_SHADOW")
    if not chat or not SH: log("shadow: TG_CHAT_SHADOW не задан или модуль не загружен: сообщения в канал выключены (записи и страница работают)"); return
    log("shadow: канал %s" % chat)
    try:
        for it in SH.snapshot():     # при первом запуске старые итоги не выкладываем
            if it["status"] in ("closed", "filtered", "void", "taken") and not SH.msg_get(it["id"]): SH.msg_set(it["id"], skip=1)
    except Exception as e: log("shadow: старт: %s" % e)
    while True:
        try: time.sleep(8); shadow_tg_step(chat)
        except Exception: log("shadow tg: " + traceback.format_exc()[-400:]); time.sleep(20)


# ---------- Сводка обучения в канале TG_CHAT_REVIEWS (одно сообщение, правится; команда /learn в личном чате работает как раньше) ----------
DGF = os.path.join(D, "tg_digest.json")


def digest_loop():
    chat = ENV.get("TG_CHAT_REVIEWS")
    if not chat or not RV: return
    log("digest: старт, канал %s" % chat)
    st = jload(DGF, {}); last_body = None; last_t = 0.0; time.sleep(20); wait_until = 0.0
    while True:
        try:
            now = time.time()
            if live_cfg().get("digest", True) and now >= wait_until:
                body = RV.summary(LRN)
                if body != last_body or now - last_t >= 1800:
                    txt = ("🧠 Обучение · обновлено %s\n\n" % datetime.now(T._tz()).strftime("%d.%m %H:%M") + body)[:4000]; mid = st.get("mid")
                    res = tg_try("editMessageText", {"chat_id": chat, "message_id": mid, "text": txt}) if mid else tg_try("sendMessage", {"chat_id": chat, "text": txt, "disable_notification": "true"})
                    if res[0] is True:
                        if not mid: st["mid"] = res[1]["result"]["message_id"]; json.dump(st, open(DGF, "w"))
                        last_body = body; last_t = now
                    elif res[0] == "wait": wait_until = time.time() + res[1] + 1
                    elif res[0] == "gone": st.pop("mid", None); json.dump(st, open(DGF, "w"))
                    else: log("digest: ошибка Telegram: %s" % str(res[1])[:200]); wait_until = time.time() + 60
        except Exception: log("digest error: " + traceback.format_exc()[-500:])
        time.sleep(300)


def seen_chat(c):
    """Запоминает чаты/каналы, откуда пришли события (для настройки маршрутизации по чатам). Секретов не содержит."""
    if not c or "id" not in c: return
    f = os.path.join(D, "tg_chats_seen.json")
    try: d = json.load(open(f))
    except Exception: d = {}
    d[str(c["id"])] = {"title": c.get("title") or c.get("username") or "", "type": c.get("type"), "t": int(time.time())}
    json.dump(d, open(f, "w"), ensure_ascii=False)


def main():
    log("tg_bot start, POS_DIR=%s" % D)
    try: api("setMyCommands", commands=[{"command": "mode", "description": "Режим: сон / монитор / авто"}, {"command": "status", "description": "Счёт, баланс, позиции"}, {"command": "tf", "description": "Таймфрейм сканера"}, {"command": "orders", "description": "Выставленные ордера и отмена"}, {"command": "alerts", "description": "Алерты: отключить / включить"}, {"command": "shadow", "description": "Теневые позиции (пропущенные сигналы)"}])
    except Exception as e: log("setMyCommands fail: %s" % e)
    threading.Thread(target=outbox_loop, daemon=True).start()
    threading.Thread(target=live_loop, daemon=True).start()
    threading.Thread(target=journal_loop, daemon=True).start()
    if SH: threading.Thread(target=SH.loop, daemon=True).start()
    threading.Thread(target=shadow_tg_loop, daemon=True).start()
    threading.Thread(target=digest_loop, daemon=True).start()
    threading.Thread(target=radar_loop, daemon=True).start()
    offset = None
    while True:
        try:
            kw = {"timeout": 25, "allowed_updates": ["message", "callback_query", "channel_post", "my_chat_member"]}
            if offset is not None: kw["offset"] = offset
            for u in api("getUpdates", **kw).get("result", []):
                offset = u["update_id"] + 1
                try:
                    if "callback_query" in u: on_callback(u["callback_query"])
                    elif "message" in u: on_message(u["message"])
                    elif "channel_post" in u: seen_chat(u["channel_post"].get("chat")); shadow_note(u["channel_post"])
                    elif "my_chat_member" in u: seen_chat(u["my_chat_member"].get("chat"))
                except Exception: log("update error: " + traceback.format_exc()[-500:])
        except Exception as e:
            log("poll error: %s" % e); time.sleep(5)


if __name__ == "__main__":
    main()
