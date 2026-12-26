#!/usr/bin/env python3
"""Служебная панель канала «Odesa' weather (служебный)»: кнопки под постом-панелью показывают расход и журнал запросов Gemini/Claude,
ответы моделей, результаты проверок текста, ошибки и блоки, хвост run.log.
Запуск из cron раз в минуту под flock: опрашивает Telegram (getUpdates, ~55 с) и отвечает на нажатия кнопок и команду /panel в служебном канале.
Ручной запуск: python3 weather_tg_admin.py --panel  (выложить и закрепить панель)   |   --once  (один опрос без ожидания)"""
import html
import json
import os
import re
import sys
import time
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone

HERE = os.environ.get("WEATHER_TG_DIR") or os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
P = lambda n: os.path.join(HERE, n)
ENV_FILE, STATE_FILE = P("tg.env"), P("admin_state.json")
CALLS, USAGE, BLOCK, RUNLOG = P("gemini_calls.jsonl"), P("gemini_usage.jsonl"), P("gemini_block.json"), P("run.log")
LIMIT = 3800

try:
    from zoneinfo import ZoneInfo
    try:
        KY = ZoneInfo("Europe/Kyiv")
    except Exception:
        KY = ZoneInfo("Europe/Kiev")
except Exception:
    KY = timezone(timedelta(hours=2))

KEYBOARD = {"inline_keyboard": [
    [{"text": "📊 Сегодня", "callback_data": "u0"}, {"text": "📊 Вчера", "callback_data": "u1"}],
    [{"text": "🕒 Запросы", "callback_data": "calls"}, {"text": "📈 По часам", "callback_data": "hours"}],
    [{"text": "💬 Ответы моделей", "callback_data": "resp"}, {"text": "✅ Проверки текста", "callback_data": "checks"}],
    [{"text": "⚠️ Ошибки и блоки", "callback_data": "err"}, {"text": "📜 run.log", "callback_data": "log"}],
]}
PANEL_TEXT = "🛠 <b>Служебная панель</b>\nЗапросы к моделям, ответы, проверки и логи. Команда /panel выкладывает панель заново."


def env():
    e = {}
    try:
        with open(ENV_FILE, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line and not line.startswith("#") and "=" in line:
                    k, v = line.split("=", 1)
                    e[k.strip()] = v.strip().strip('"').strip("'")
    except FileNotFoundError:
        pass
    return e


E = env()
TOKEN, ADMIN = E.get("WEATHER_TG_TOKEN"), E.get("WEATHER_TG_ADMIN_CHAT_ID")


def tg(method, **params):
    data = urllib.parse.urlencode({k: (json.dumps(v) if isinstance(v, (dict, list)) else v) for k, v in params.items()}).encode()
    try:
        with urllib.request.urlopen(urllib.request.Request("https://api.telegram.org/bot%s/%s" % (TOKEN, method), data=data),
                                    timeout=params.get("timeout", 0) + 20) as r:
            return json.loads(r.read().decode())
    except urllib.error.HTTPError as e:
        try:
            return json.loads(e.read().decode())
        except Exception:
            return {"ok": False, "description": "HTTP %s" % e.code}
    except Exception as e:
        return {"ok": False, "description": str(e)[:100]}


def send(text, markup=None):
    kw = {"chat_id": ADMIN, "text": text, "parse_mode": "HTML", "disable_notification": "true", "disable_web_page_preview": "true"}
    if markup:
        kw["reply_markup"] = markup
    r = tg("sendMessage", **kw)
    if not r.get("ok"):   # на случай битой разметки: повтор простым текстом
        kw.pop("parse_mode")
        kw["text"] = html.unescape(re.sub(r"<[^>]+>", "", text))
        r = tg("sendMessage", **kw)
    return r


def jl(path, last=None):
    rows = []
    try:
        with open(path, encoding="utf-8") as f:
            lines = f.readlines()
    except FileNotFoundError:
        return rows
    for line in (lines[-last:] if last else lines):
        try:
            rows.append(json.loads(line))
        except Exception:
            pass
    return rows


def ky(ts, fmt="%H:%M:%S"):
    try:
        return datetime.strptime(ts, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc).astimezone(KY).strftime(fmt)
    except Exception:
        return "?"


def sm(model):
    return str(model or "?").replace("gemini-", "").replace("claude-", "c-")


def kt(n):
    n = int(n or 0)
    return "%.1fK" % (n / 1000.0) if n >= 1000 else str(n)


def clip_pre(lines, head=""):
    """Строки в <pre>, самые старые отбрасываются, если не влезает в лимит Telegram."""
    out = list(lines)
    while out and len(head) + sum(len(html.escape(l)) + 1 for l in out) + 20 > LIMIT:
        out.pop(0)
    return head + "<pre>" + html.escape("\n".join(out)) + "</pre>"


def v_usage(back):
    import weather_tg_usage as u
    return u.build(datetime.now(timezone.utc), back=back)


def v_calls():
    rows = [r for r in jl(CALLS, 400) if r.get("kind") != "check"][-22:]
    if not rows:
        return "Подробный журнал запросов пуст: он ведётся с момента обновления, ждём первых вызовов."
    lines = []
    for r in rows:
        st = r.get("status")
        ms = r.get("ms")
        tail = ("%.1fс" % (ms / 1000.0) if ms else "") + ((" %s→%s" % (kt(r.get("in")), kt(int(r.get("out") or 0) + int(r.get("think") or 0))) if r.get("in") else "") if st == 200 else "")
        lines.append("%s %-11s %-13s %-4s %s" % (ky(r.get("ts")), sm(r.get("model"))[:11], str(r.get("purpose") or "")[:13], st, tail))
    return clip_pre(lines, "<b>Последние запросы</b> (время Киева; вход→выход токенов)\n")


def v_hours():
    today = datetime.now(timezone.utc).astimezone(KY).strftime("%Y-%m-%d")
    per = {}
    for r in jl(USAGE):
        if ky(r.get("ts"), "%Y-%m-%d") != today:
            continue
        h = ky(r.get("ts"), "%H")
        d = per.setdefault(h, {})
        m = sm(r.get("model"))
        a = d.setdefault(m, [0, 0])
        a[0 if str(r.get("status")) == "200" else 1] += 1
    if not per:
        return "За сегодня запросов в журнале нет."
    lines = []
    tot = [0, 0]
    for h in sorted(per):
        parts = []
        for m in sorted(per[h]):
            a = per[h][m]
            tot[0] += a[0]
            tot[1] += a[1]
            parts.append("%s %d✔ %d✖" % (m[:9], a[0], a[1]))
        lines.append("%s  %s" % (h, "  ".join(parts)))
    lines.append("")
    lines.append("Всего: %d ответов, %d ошибок" % tuple(tot))
    return clip_pre(lines, "<b>Запросы по часам</b> за сегодня (Киев; ✔ ответ, ✖ ошибка)\n")


def v_resp():
    rows = [r for r in jl(CALLS, 200) if r.get("kind") != "check" and r.get("status") == 200 and r.get("resp")][-4:]
    if not rows:
        return "Ответов моделей в журнале пока нет."
    blocks = []
    for r in rows:
        head = "<b>%s %s · %s</b> %s" % (ky(r.get("ts"), "%H:%M"), html.escape(str(r.get("purpose") or "")), html.escape(sm(r.get("model"))),
                                         ("%.1fс" % (r["ms"] / 1000.0)) if r.get("ms") else "")
        blocks.append(head + "\n<pre>" + html.escape(str(r.get("resp"))[:650]) + "</pre>")
    while len("\n".join(blocks)) > LIMIT and len(blocks) > 1:
        blocks.pop(0)
    return "\n".join(blocks)[:LIMIT + 200]


def v_checks():
    rows = [r for r in jl(CALLS, 300) if r.get("kind") == "check"][-10:]
    if not rows:
        return "Результатов проверки текста пока нет."
    lines = []
    for r in rows:
        mark = "OK " if r.get("ok") else "ОТКЛОНЁН"
        lines.append("%s %s %s %s" % (ky(r.get("ts"), "%H:%M"), mark, r.get("field"), sm(r.get("model"))))
        lines.append("  " + str(r.get("text") or "")[:170].replace("\n", " "))
        if not r.get("ok"):
            lines.append("  причина: " + "; ".join(r.get("probs") or [])[:200])
    return clip_pre(lines, "<b>Проверки текста</b> (после ответа модели)\n")


def v_err():
    lines = []
    try:
        with open(BLOCK, encoding="utf-8") as f:
            blk = json.load(f)
    except Exception:
        blk = {}
    now = time.time()
    act = {m: float(t) for m, t in blk.items() if float(t) > now}
    lines.append("Блоки моделей:")
    if act:
        for m, t in sorted(act.items()):
            lines.append("  %s ещё %d мин" % (sm(m), int((t - now) // 60) + 1))
    else:
        lines.append("  нет")
    lines.append("")
    rows = [r for r in jl(CALLS, 400) if r.get("kind") != "check" and r.get("status") != 200][-14:]
    if rows:
        lines.append("Последние сбои:")
        for r in rows:
            lines.append("%s %s %s %s" % (ky(r.get("ts")), sm(r.get("model"))[:9], r.get("status"), str(r.get("err") or "")[:80].replace("\n", " ")))
    else:
        for r in [x for x in jl(USAGE, 300) if str(x.get("status")) != "200"][-14:]:
            lines.append("%s %s %s %s" % (ky(r.get("ts")), sm(r.get("model"))[:9], r.get("status"), r.get("purpose")))
    return clip_pre(lines, "<b>Ошибки и блоки</b>\n")


def v_log():
    try:
        with open(RUNLOG, "rb") as f:
            f.seek(0, 2)
            f.seek(max(0, f.tell() - 12000))
            raw = f.read().decode("utf-8", "ignore").split("\n")[1:]
    except Exception as e:
        return "run.log недоступен: %s" % e
    lines = [l[:170] for l in raw if l.strip()][-45:]
    return clip_pre(lines, "<b>run.log</b> (хвост)\n")


VIEWS = {"u0": lambda: v_usage(0), "u1": lambda: v_usage(1), "calls": v_calls, "hours": v_hours, "resp": v_resp, "checks": v_checks, "err": v_err, "log": v_log}


def post_panel(state):
    r = send(PANEL_TEXT, KEYBOARD)
    mid = (r.get("result") or {}).get("message_id")
    if mid:
        state["panel_id"] = mid
        tg("pinChatMessage", chat_id=ADMIN, message_id=mid, disable_notification="true")
    return bool(mid)


def load_state():
    try:
        with open(STATE_FILE, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def save_state(s):
    with open(STATE_FILE, "w", encoding="utf-8") as f:
        json.dump(s, f)


def buffer_status(key=None):
    """Проверка ключа Buffer и канала TikTok. Ключ нигде не печатается."""
    import weather_tg_buffer as buf
    key = key or buf._repo_key()
    if not key:
        return False, "ключа Buffer на сервере нет"
    try:
        org = buf._gql(key, "{ account { organizations { id } } }")["account"]["organizations"][0]["id"]
        chans = buf._gql(key, "query($o: OrganizationId!) { channels(input: {organizationId: $o}) { name service isDisconnected } }", {"o": org})["channels"]
    except Exception as e:
        return False, "Buffer не принял ключ: %s" % str(e)[:150]
    tt = ["%s (%s)" % (c["name"], "отключён" if c["isDisconnected"] else "подключён") for c in chans if c["service"] == "tiktok"]
    return True, "ключ работает; TikTok: %s" % (", ".join(tt) or "канала нет")


def save_buffer_key(key, path="/opt/weather-pipeline/repo/.env"):
    try:
        with open(path, encoding="utf-8") as f:
            lines = [l for l in f.read().splitlines() if not l.startswith("BUFFER_API_KEY=")]
    except FileNotFoundError:
        lines = []
    tmp = path + ".bak_tmp"   # *.bak* в .gitignore
    with open(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w", encoding="utf-8") as f:
        f.write("\n".join(lines + ["BUFFER_API_KEY=" + key]) + "\n")
    os.replace(tmp, path)


def buffer_command(message_id, arg):
    """/buffer — статус; /buffer КЛЮЧ — проверить, сохранить на сервере и стереть сообщение."""
    note = ""
    if arg and not tg("deleteMessage", chat_id=ADMIN, message_id=message_id).get("ok"):
        note = "\nСообщение с ключом не удалось стереть, удали его вручную."
    ok, text = buffer_status(arg or None)
    if arg:
        if ok:
            save_buffer_key(arg)
            text = "новый ключ сохранён, " + text
        else:
            text += " (прежний ключ не менялся)"
    send("Buffer: " + html.escape(text) + note)


def handle(u, state, last_press):
    cq = u.get("callback_query")
    if cq:
        chat = str(((cq.get("message") or {}).get("chat") or {}).get("id", ""))
        data = cq.get("data")
        if chat != str(ADMIN) or data not in VIEWS:
            tg("answerCallbackQuery", callback_query_id=cq["id"])
            return
        tg("answerCallbackQuery", callback_query_id=cq["id"], text="Готовлю…")
        if time.time() - last_press.get(data, 0) < 3:
            return
        last_press[data] = time.time()
        try:
            text = VIEWS[data]()
        except Exception as e:
            text = "Не удалось собрать отчёт: %s: %s" % (type(e).__name__, e)
        send(text)
        return
    cp = u.get("channel_post") or u.get("message")
    if cp and str((cp.get("chat") or {}).get("id")) == str(ADMIN):
        t = (cp.get("text") or "").strip().lower()
        words = (cp.get("text") or "").split()
        if words and words[0].lower().split("@")[0] == "/buffer":
            buffer_command(cp.get("message_id"), words[1] if len(words) > 1 else "")
        elif t.startswith(("/panel", "/menu", "/start")):
            post_panel(state)
            tg("deleteMessage", chat_id=ADMIN, message_id=cp.get("message_id"))


def main():
    if not TOKEN or not ADMIN:
        print("нет WEATHER_TG_TOKEN или WEATHER_TG_ADMIN_CHAT_ID")
        return
    state = load_state()
    if "--panel" in sys.argv:
        print("панель выложена" if post_panel(state) else "панель НЕ выложена")
        save_state(state)
        return
    once = "--once" in sys.argv
    t_end = time.time() + (1 if once else 55)
    last_press = {}
    while True:
        wait = 0 if once else max(1, min(25, int(t_end - time.time()) - 2))
        r = tg("getUpdates", offset=state.get("offset", 0), timeout=wait, allowed_updates=["callback_query", "channel_post", "message"])
        if r.get("ok"):
            for u in r.get("result", []):
                state["offset"] = u["update_id"] + 1
                try:
                    handle(u, state, last_press)
                except Exception as e:
                    print("%s сбой обработки: %s: %s" % (datetime.now(timezone.utc).strftime("%H:%M:%S"), type(e).__name__, e))
                save_state(state)
        else:
            print("%s getUpdates: %s" % (datetime.now(timezone.utc).strftime("%H:%M:%S"), r.get("description")))
            time.sleep(4)
        if once or time.time() >= t_end - 3:
            break


if __name__ == "__main__":
    try:
        if os.path.exists(P("admin.log")) and os.path.getsize(P("admin.log")) > 200000:
            os.remove(P("admin.log"))
    except Exception:
        pass
    main()
