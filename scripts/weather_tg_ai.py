# -*- coding: utf-8 -*-
"""Общий слой моделей для канала (первым Claude Haiku 5.5, запасные Gemini): вердикт к сводке ГМЦ и практическая строка к тревогам.

Модуль самодостаточный (не импортирует остальные weather_tg_*), чтобы его могли подключать и лента, и выпуски.
Ключ GEMINI_API_KEY берётся из .env основного пайплайна. Общий бюджет времени на запуск задаётся budget(сек),
по умолчанию 240 с: по решению пользователя можно ждать до ~5 минут, при неудаче публикуется шаблон.
"""
import json
import os
import re
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone

PIPELINE_ENV = "/opt/weather-pipeline/repo/.env"
GEMINI_CHAIN = [("gemini-3.7-flash", {"thinkingLevel": "low"}), ("gemini-3.5-flash", {"thinkingLevel": "low"}),
                ("gemini-3.8-flash", {"thinkingLevel": "low"}), ("gemini-2.5-flash", None)]
# запрещённые слова: занятия на воде (война), технические термины
BANNED_WORDS = ("купан", "купат", "плавани", "плавать", "яхт", "лодк", "катер", "судов", "судн", "корабл", "пляж", "парус",
                "серф", "сёрф", "рыбал", "морж", "ансамбл", "модел", "gemini", "станци",
                # обращения к читателям и пожелания (решение пользователя: без этого)
                "одессит", "дорогие", "дорогой", "дорогих", "друзья", "друзей", "уважаем", "подписчик", "читател", "наслаждайтесь",
                "спокойной ночи", "хорошего дня", "доброе утро", "добрый вечер",
                "пасмурност", "ясност")
_deadline = [None]
ERRS = []   # ошибки моделей текущего вызова (для лога: почему сработал запасной вариант)
CALLER = None   # если задан: функция (system, prompt) -> (dict, имя_модели) вместо Gemini (для Claude и сравнения моделей)
USAGE = []      # (модель, токены входа, токены выхода) для расчёта стоимости
PURPOSE = ""    # для чего сейчас запрос (verdict, alert, advice, outlook, review, issue...): пишется в журнал расхода
USAGE_LOG = os.path.join(os.path.dirname(os.path.abspath(__file__)), "gemini_usage.jsonl")


def log_request(model, status, usage=None):
    """Каждое обращение к Gemini в журнал (время UTC, модель, назначение, статус): по нему считаем расход суточной квоты (20 запросов на модель)."""
    try:
        with open(USAGE_LOG, "a", encoding="utf-8") as f:
            rec = {"ts": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), "model": model, "purpose": PURPOSE, "status": status}
            if isinstance(usage, dict):   # токены из usageMetadata: вход, ответ, рассуждение (выход для стоимости = out + think)
                rec["in"] = int(usage.get("promptTokenCount") or 0)
                rec["out"] = int(usage.get("candidatesTokenCount") or 0)
                rec["think"] = int(usage.get("thoughtsTokenCount") or 0)
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    except Exception:
        pass


# ---- подробный журнал вызовов (2026-12-02): что ушло, что вернулось, сколько заняло; читает weather_tg_admin.py (кнопки служебного канала) ----
CALLS_LOG = os.path.join(os.path.dirname(os.path.abspath(__file__)), "gemini_calls.jsonl")


def log_detail(rec):
    try:
        rec = dict(rec)
        rec.setdefault("ts", datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"))
        rec.setdefault("purpose", PURPOSE)
        with open(CALLS_LOG, "a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
        if os.path.getsize(CALLS_LOG) > 700000:
            with open(CALLS_LOG, encoding="utf-8") as f:
                keep = f.readlines()[-250:]
            with open(CALLS_LOG, "w", encoding="utf-8") as f:
                f.writelines(keep)
    except Exception:
        pass


# ---- блокировка моделей Gemini (2026-12-02): исчерпанную или сбойную модель не дёргаем до срока, иначе каждый 503/ERR тратит суточную квоту (20/сутки на модель) ----
BLOCK_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "gemini_block.json")


def _blocks():
    try:
        with open(BLOCK_FILE, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def blocked_until(model):
    try:
        return float(_blocks().get(model, 0))
    except Exception:
        return 0.0


def set_block(model, until):
    try:
        now = time.time()
        b = {k: v for k, v in _blocks().items() if float(v) > now}
        if until is None:
            b.pop(model, None)
        else:
            b[model] = until
        tmp = BLOCK_FILE + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(b, f)
        os.replace(tmp, BLOCK_FILE)
    except Exception:
        pass


def next_quota_reset():
    """Ближайший сброс суточной квоты: 00:00 по Тихому океану (+1 минута запаса)."""
    from datetime import datetime, timedelta
    try:
        from zoneinfo import ZoneInfo
        now = datetime.now(ZoneInfo("America/Los_Angeles"))
        return (now + timedelta(days=1)).replace(hour=0, minute=1, second=0, microsecond=0).timestamp()
    except Exception:
        return time.time() + 6 * 3600


def budget(sec):
    _deadline[0] = time.time() + sec


def left():
    return None if _deadline[0] is None else _deadline[0] - time.time()


def gemini_key():
    try:
        with open(PIPELINE_ENV, encoding="utf-8") as f:
            for line in f:
                if line.startswith("GEMINI_API_KEY="):
                    return line.strip().split("=", 1)[1].strip().strip('"').strip("'")
    except Exception:
        pass
    return os.environ.get("GEMINI_API_KEY")


def quota_info(raw):
    """Что именно исчерпано и когда сбросится, из тела ответа 429 (QuotaFailure, RetryInfo). Короткая строка для лога."""
    try:
        err = json.loads(raw).get("error", {})
    except Exception:
        return "[тело не разобрано: %s]" % raw[:120].replace("\n", " ")
    bits = []
    for d in err.get("details", []):
        typ = str(d.get("@type", ""))
        if typ.endswith("QuotaFailure"):
            for v in d.get("violations", []):
                q = str(v.get("quotaId") or v.get("quotaMetric") or "").split("/")[-1]
                m = str(v.get("quotaMetric", "")).split("/")[-1]
                dim = v.get("quotaDimensions") or {}
                bits.append("лимит %s%s%s" % (q or "?", (" (%s)" % m) if m and m != q else "",
                                              (" модель %s" % dim["model"]) if dim.get("model") else ""))
                if "perday" in q.lower().replace("_", "") or "per_day" in q.lower():
                    bits.append("суточный: сброс в 10:00 по Киеву")
        elif typ.endswith("RetryInfo"):
            bits.append("повтор через %s" % d.get("retryDelay", "?"))
    if not bits:
        bits.append((err.get("message") or "")[:140].replace("\n", " "))
    return "[" + "; ".join(bits) + "]"


def gemini_json(system, prompt, key, per_try=60, chain=None):
    """JSON-ответ Gemini по цепочке моделей, не дольше общего бюджета времени."""
    last = None
    for model, thinking in (chain or GEMINI_CHAIN):
        bu = blocked_until(model)
        if bu > time.time():
            last = "%s пропущена (блок ещё %d мин)" % (model, int((bu - time.time()) // 60) + 1)
            ERRS.append(last)
            log_detail({"model": model, "status": "skip", "err": last})
            continue
        for attempt in (1, 2):
            rem = left()
            if rem is not None and rem < 10:
                raise RuntimeError("бюджет времени исчерпан (%s)" % (last or "нет ответа"))
            body = {"contents": [{"parts": [{"text": prompt}]}], "systemInstruction": {"parts": [{"text": system}]},
                    "generationConfig": {"responseMimeType": "application/json"}}
            if thinking:
                body["generationConfig"]["thinkingConfig"] = thinking
            t0 = time.time()
            url = "https://generativelanguage.googleapis.com/v1beta/models/%s:generateContent?key=%s" % (model, key)
            try:
                req = urllib.request.Request(url, data=json.dumps(body).encode(), headers={"Content-Type": "application/json"}, method="POST")
                with urllib.request.urlopen(req, timeout=min(per_try, rem) if rem else per_try) as r:
                    resp = json.loads(r.read().decode())
                log_request(model, 200, resp.get("usageMetadata"))
                set_block(model, None)
                parts = resp["candidates"][0]["content"]["parts"]
                rtxt = "".join(p.get("text", "") for p in parts if not p.get("thought"))
                um = resp.get("usageMetadata") or {}
                log_detail({"model": model, "status": 200, "ms": int((time.time() - t0) * 1000), "in": um.get("promptTokenCount"), "out": um.get("candidatesTokenCount"),
                            "think": um.get("thoughtsTokenCount"), "sys": len(system), "pr": len(prompt), "prompt": prompt[:1500], "resp": rtxt[:1500]})
                return json.loads(rtxt), model
            except urllib.error.HTTPError as e:
                last = "%s HTTP %s" % (model, e.code)
                log_request(model, e.code)
                try:
                    raw = e.read().decode("utf-8", "ignore")
                except Exception:
                    raw = ""
                ebody = raw.lower()
                log_detail({"model": model, "status": e.code, "ms": int((time.time() - t0) * 1000), "attempt": attempt, "err": raw[:200], "pr": len(prompt)})
                if e.code == 429:
                    last += " " + quota_info(raw)
                ERRS.append(last)
                flat = ebody.replace(" ", "").replace("_", "")
                if e.code == 429 and ("quota" in ebody or "billing" in ebody or "perday" in flat):
                    set_block(model, next_quota_reset() if "perday" in flat else time.time() + 120)
                    break   # ждать бесполезно, следующая модель цепочки
                if e.code == 429 and attempt == 1:   # минутный лимит: один повтор; 5xx не повторяем (каждый запрос тратит квоту 20/сутки), идём к следующей модели
                    time.sleep(5)
                    continue
                if e.code >= 500:
                    set_block(model, time.time() + 600)   # 503 тоже расходует квоту: 10 минут не трогаем модель
                break
            except Exception as e:
                last = "%s %s" % (model, str(e)[:100])
                log_request(model, "ERR")
                log_detail({"model": model, "status": "ERR", "ms": int((time.time() - t0) * 1000), "attempt": attempt, "err": str(e)[:150]})
                set_block(model, time.time() + 300)
                ERRS.append(last)
                break
    raise RuntimeError(last or "gemini failed")


def anthropic_key():
    try:
        with open(PIPELINE_ENV, encoding="utf-8") as f:
            for line in f:
                if line.startswith("ANTHROPIC_API_KEY="):
                    return line.strip().split("=", 1)[1].strip().strip('"').strip("'")
    except Exception:
        pass
    return os.environ.get("ANTHROPIC_API_KEY")


CLAUDE_MODEL = "claude-haiku-5-5"


def have_model():
    """Есть ли хоть один ключ (Claude или Gemini)."""
    return bool(anthropic_key() or gemini_key())


def _claude_block(model, code, body):
    """Блокировка Claude после сбоя, чтобы каждый пост не ждал заведомо мёртвый вызов: нет денег/ключ 30 мин, лимит 3 мин, прочее 2 мин."""
    low = (body or "").lower()
    if code in (401, 402, 403) or "credit" in low or "billing" in low:
        set_block(model, time.time() + 1800)
    elif code == 429:
        set_block(model, time.time() + 180)
    else:
        set_block(model, time.time() + 120)


def claude_json(model, max_tokens=3000):
    """Фабрика CALLER для Claude: возвращает функцию (system, prompt) -> (dict, model)."""
    def call(system, prompt):
        key = anthropic_key()
        if not key:
            raise RuntimeError("нет ANTHROPIC_API_KEY")
        rem = left()
        t0 = time.time()
        # thinking выключено: Haiku 5.5 по умолчанию сначала «думает» и на длинных текстах (выпуски) все токены уходили в рассуждение, текст приходил пустым (07.12.2026)
        body = {"model": model, "max_tokens": max_tokens, "system": system, "messages": [{"role": "user", "content": prompt}],
                "thinking": {"type": "disabled"}}
        req = urllib.request.Request("https://api.anthropic.com/v1/messages", data=json.dumps(body).encode(), method="POST",
                                     headers={"x-api-key": key, "anthropic-version": "2023-06-01", "content-type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=min(90, rem) if rem else 90) as r:
                resp = json.loads(r.read().decode())
        except urllib.error.HTTPError as e:
            eb = e.read().decode("utf-8", "ignore")[:160]
            log_request(model, e.code)
            log_detail({"model": model, "status": e.code, "ms": int((time.time() - t0) * 1000), "err": eb})
            _claude_block(model, e.code, eb)
            raise RuntimeError("%s HTTP %s %s" % (model, e.code, eb))
        except Exception as e:
            log_request(model, "ERR")
            _claude_block(model, 0, "")
            raise RuntimeError("%s %s" % (model, str(e)[:100]))
        if blocked_until(model):
            set_block(model, None)
        txt = "".join(b.get("text", "") for b in resp.get("content", []) if b.get("type") == "text")
        if not txt.strip():
            raise RuntimeError("%s пустой ответ (stop_reason=%s)" % (model, resp.get("stop_reason")))
        u = resp.get("usage", {})
        USAGE.append((model, u.get("input_tokens", 0), u.get("output_tokens", 0)))
        log_request(model, 200, {"promptTokenCount": u.get("input_tokens", 0), "candidatesTokenCount": u.get("output_tokens", 0)})
        log_detail({"model": model, "status": 200, "ms": int((time.time() - t0) * 1000), "in": u.get("input_tokens"), "out": u.get("output_tokens"),
                    "sys": len(system), "pr": len(prompt), "prompt": prompt[:1500], "resp": txt[:1500]})
        a, b = txt.find("{"), txt.rfind("}")
        return json.loads(txt[a:b + 1]), model
    return call


def env_flag(name):
    try:
        with open(PIPELINE_ENV, encoding="utf-8") as f:
            for line in f:
                if line.startswith(name + "="):
                    return line.strip().split("=", 1)[1].strip().strip('"').strip("'").lower() in ("1", "true", "yes", "on")
    except Exception:
        pass
    return os.environ.get(name, "").lower() in ("1", "true", "yes", "on")


def _smart_call_raw(system, prompt):
    """Порядок моделей (решение пользователя 05.12.2026): 1) Claude Haiku 5.5; 2) Gemini 4 Hydrogen, 3.8 Flash, 3.5 Flash; 3) Gemini 2.5 Flash (качество ниже).
    Claude при сбое или отсутствии денег на счёте блокируется (_claude_block) и на это время пропускается, посты идут через Gemini.
    Выключатель Claude: CHANNEL_CLAUDE_OFF=true в .env."""
    key = gemini_key()
    errs = []
    del ERRS[:]
    if anthropic_key() and not env_flag("CHANNEL_CLAUDE_OFF"):
        bu = blocked_until(CLAUDE_MODEL)
        if bu > time.time():
            ERRS.append("%s пропущена (блок ещё %d мин)" % (CLAUDE_MODEL, int((bu - time.time()) // 60) + 1))
        else:
            try:
                return claude_json(CLAUDE_MODEL)(system, prompt)
            except Exception as e:
                errs.append(str(e)[:80])
                ERRS.append(str(e)[:120])
    if key:
        try:
            # gemini-4-hydrogen отвечает на бесплатной квоте ключа (проверено 25.11.2026), текст богаче; затем 3.8 и 3.5 flash
            return gemini_json(system, prompt, key, per_try=90, chain=[("gemini-4-hydrogen", None), ("gemini-3.8-flash", {"thinkingLevel": "low"}), ("gemini-3.5-flash", {"thinkingLevel": "low"})])
        except Exception as e:
            errs.append(str(e)[:80])
            ERRS.append(str(e)[:120])
        try:
            return gemini_json(system, prompt, key, chain=[("gemini-2.5-flash", None)])
        except Exception as e:
            errs.append(str(e)[:80])
    raise RuntimeError("; ".join(errs) or "нет моделей")


def soften(art):
    """Мелкие стилевые огрехи чиним кодом, без повторного запроса к Gemini: «!» → точка (в конце заголовка просто убирается)."""
    if not isinstance(art, dict):
        return art
    out = {}
    for k, v in art.items():
        if isinstance(v, str) and "!" in v:
            v = re.sub(r"\s*!+\s*$", "" if k == "headline" else ".", v)
            v = re.sub(r"\s*!+", ".", v)
            v = v.replace("..", ".")
        out[k] = v
    return out


def smart_call(system, prompt):
    art, model = _smart_call_raw(system, prompt)
    return soften(art), model


def nums(t):
    return set(x.replace(".", ",") for x in re.findall(r"\d+(?:[.,]\d+)?", t))


def sun_times(day, zenith=90.833):
    """Восход и закат в Одессе (приближение NOAA) для даты day (aware datetime Киев). Возвращает (восход, закат) aware."""
    import math
    from datetime import datetime, timedelta, timezone
    lat, lon = 46.48, 30.72
    n = day.timetuple().tm_yday
    g = 2 * math.pi / 365 * (n - 1)
    eq = 229.18 * (0.000075 + 0.001868 * math.cos(g) - 0.032077 * math.sin(g) - 0.014615 * math.cos(2 * g) - 0.040849 * math.sin(2 * g))
    dec = 0.006918 - 0.399912 * math.cos(g) + 0.070257 * math.sin(g) - 0.006758 * math.cos(2 * g) + 0.000907 * math.sin(2 * g)
    la = math.radians(lat)
    ha = math.degrees(math.acos(math.cos(math.radians(zenith)) / (math.cos(la) * math.cos(dec)) - math.tan(la) * math.tan(dec)))
    base = datetime(day.year, day.month, day.day, tzinfo=timezone.utc)
    rise = base + timedelta(minutes=720 - 4 * (lon + ha) - eq)
    sset = base + timedelta(minutes=720 - 4 * (lon - ha) - eq)
    return rise.astimezone(day.tzinfo), sset.astimezone(day.tzinfo)


def light_times(day):
    """Световой день в Одессе: (начало гражданских сумерек, восход, закат, конец гражданских сумерек), aware-даты Киева.
    Гражданские сумерки: Солнце до 6 градусов под горизонтом, это реальное «светает» и «темнеет» для человека."""
    rise, sset = sun_times(day)
    dawn, dusk = sun_times(day, 96.0)
    return dawn, rise, sset, dusk


# (порог ощущаемой температуры, вес куртки, куртка (вин. падеж), доп. предметы)
OUTFITS = [(-10, 4, "тёплую куртку", ("шапку", "шарф", "перчатки")), (-3, 3, "зимнюю куртку", ("шапку", "перчатки")),
           (3, 2, "тёплую куртку", ("шапку",)), (9, 1, "куртку", ("шапку",)), (15, 0, "лёгкую куртку или плотную кофту", ())]


def outfit(f):
    for lim, w, jk, ex in OUTFITS:
        if f <= lim:
            return w, jk, set(ex), ex
    return None


def join_items(items):
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " и " + items[-1]


# общепринятые рамки времени суток (местное время)
DAYPARTS = ((6, "утро"), (12, "день"), (17, "вечер"), (23, "ночь"))


def part_of_day(dt):
    """Утро 06:00-12:00, день 12:00-17:00, вечер 17:00-23:00, ночь 23:00-06:00."""
    h = dt.hour
    if h < 6 or h >= 23:
        return "ночь"
    if h < 12:
        return "утро"
    if h < 17:
        return "день"
    return "вечер"


def sun_context(now_local):
    """Фраза для промпта: что за окном сейчас. Возвращает (текст, тёмное_время)."""
    from datetime import timedelta
    dawn, rise, sset, dusk = light_times(now_local)
    part = part_of_day(now_local)
    if now_local > sset and part == "день":
        part = "вечер"   # солнце село: по-человечески уже вечер
    if now_local < dawn or now_local > dusk:
        phase, dark = "%s, на улице темно" % part, True
    elif now_local < rise:
        phase, dark = "%s, светает (утренние сумерки), солнце ещё не взошло" % part, False
    elif now_local < rise + timedelta(minutes=30):
        phase, dark = "%s, рассвет" % part, False
    elif now_local > sset:
        phase, dark = "%s, вечерние сумерки: солнце село, но ещё не стемнело (это вечер, не ночь)" % part, False
    elif now_local > sset - timedelta(minutes=40):
        phase, dark = "%s, солнце скоро сядет" % part, False
    else:
        phase, dark = "%s, светлое время суток" % part, False
    return "Сейчас %s местного времени: %s (сегодня утренние сумерки с %s, восход %s, закат %s, вечерние сумерки до %s)." % (
        now_local.strftime("%H:%M"), phase, dawn.strftime("%H:%M"), rise.strftime("%H:%M"), sset.strftime("%H:%M"), dusk.strftime("%H:%M")), dark


# --- исправления текста кодом (после генерации, до проверки) ---
_WORD_FIXES = {"акварелью": "акваторией", "акварели": "акватории", "акварель": "акватория"}
_WORD_FIX_RE = re.compile(r"\b(" + "|".join(_WORD_FIXES) + r")\b", re.I)
_DEC_RE = re.compile(r"(?<![\d.])(?!(?:0[1-9]|[12]\d|3[01])\.(?:0[1-9]|1[0-2])(?![\d.]))(\d+)\.(\d{1,2})(?![\d.])")


_COOL = {"прохладнее": "холоднее", "прохладно": "холодно", "прохлады": "холода", "прохладе": "холоде",
         "прохладу": "холод", "прохладой": "холодом", "прохлада": "холод"}
_COOL.update({"прохладн" + a: "холодн" + a for a in ("ый", "ая", "ое", "ые", "ой", "ую", "ым", "ом", "ых", "ыми", "ому", "ого")})
_COOL_RE = re.compile(r"\b(" + "|".join(sorted(_COOL, key=len, reverse=True)) + r")\b", re.I)


def _summer():
    """«Прохлада» уместна только летом (по замечанию пользователя): июнь-август."""
    return datetime.now(timezone.utc).month in (6, 7, 8)


def _cool(m):
    w = m.group(1)
    r = _COOL[w.lower()]
    return r[:1].upper() + r[1:] if w[:1].isupper() else r


USED_LOG = []   # принятые тексты этого запуска: (что за текст, модель, начало текста), для заметки в служебный канал
_FIELD_LABELS = {"verdict": "вердикт ГМЦ", "advice": "строка к тревоге", "outlook": "прогноз", "review": "обзор"}


def model_label(model):
    """«gemini-3.8-flash» -> «Gemini 3.8 Flash», «claude-haiku-5-5» -> «Claude Haiku 5.5»."""
    out = []
    for t in str(model or "").strip().split("-"):
        if not t:
            continue
        if t.isdigit() and out and out[-1].replace(".", "").isdigit():
            out[-1] += "." + t
        else:
            out.append(t if t[0].isdigit() else t.capitalize())
    return " ".join(out)


def note_model(model, field="", text=""):
    """Запомнить, какая модель написала принятый текст (в посты ничего не пишется, заметка уходит в служебный канал)."""
    USED_LOG.append((_FIELD_LABELS.get(field, field or "текст"), model_label(model), " ".join(str(text).split())[:70]))


def models_note(title=""):
    """HTML-заметка для служебного канала: какая модель писала какой текст. Пусто, если ИИ не участвовал."""
    if not USED_LOG:
        return ""
    import html as _h
    L = ["🤖 <b>Модели текстов</b>" + (" · %s" % _h.escape(title) if title else "")]
    for lab, m, snip in USED_LOG:
        L.append("• %s: <b>%s</b>%s" % (lab, _h.escape(m), (" — «%s…»" % _h.escape(snip)) if snip else ""))
    return "\n".join(L)


_DEG_RE = re.compile(r"(\d)\s?°\s?[CС]\b")        # «2,7 °C» / «2,7°С» (в т.ч. кириллическая С)
_DEG_BARE_RE = re.compile(r"(\d)\s?°(?![CС\w])")   # «2,7°» без буквы


def degc(text):
    """Единый формат температуры (решение пользователя 04.12): «+5,7°C», «−3°C» (латинская C, без пробела)."""
    if not text:
        return text
    text = _DEG_RE.sub(r"\1°C", text)
    return _DEG_BARE_RE.sub(r"\1°C", text)
_MINUS_RE = re.compile(r"(?<![\w−-])-(?=\d)")
_ABOUT_RE = re.compile(r"\b(?:около|примерно|порядка)\s+(?=[+−-]?\d+,\d)", re.I)
_ADJ_GEN = re.compile(r"\bощутим(?:ой|ый|ая|ое)\s+(холода|мороза|тепла|ветра|дискомфорта|холодка|озноба)\b", re.I)


def fix_text(text):
    """Типовые огрехи Gemini чиним кодом: путаница слов («акварель» вместо «акватория») и десятичная точка вместо запятой."""
    if not text:
        return text

    def _w(m):
        w = m.group(1)
        r = _WORD_FIXES[w.lower()]
        return r[:1].upper() + r[1:] if w[:1].isupper() else r
    text = _WORD_FIX_RE.sub(_w, text)
    text = re.sub(r"\b(?:в|на)\s+Таирове\b", "на Таирова", text)   # «Таирова» не склоняется (решение пользователя 12.12)
    text = re.sub(r"\bТаирове\b", "Таирова", text)
    text = degc(text)                          # «2,7 °C» / «2,7°» -> «2,7°C»
    text = _MINUS_RE.sub("−", text)            # «-3» -> «−3»
    text = _ABOUT_RE.sub("", text)             # «около +5,7°»: при точности до десятых «около» не пишем
    text = _ADJ_GEN.sub(lambda m: "ощутимого " + m.group(1), text)   # «ощутимой холода» -> «ощутимого холода»
    if not _summer():
        text = _COOL_RE.sub(_cool, text)
    return _DEC_RE.sub(r"\1,\2", text)


DARK_WORDS = ("солн", "светл", "светает", "светле", "рассвет", "ярк")


_MORPH = None


def typos(text, facts=""):
    """Слова, которых нет в словаре русского языка (опечатки вроде «перчих»). Слова из фактов (имена станций и т. п.) и слова с общим
    началом из фактов пропускаются. Без библиотеки pymorphy3 проверка выключена (возвращает пусто)."""
    global _MORPH
    if _MORPH is None:
        try:
            import pymorphy3
            _MORPH = pymorphy3.MorphAnalyzer()
        except Exception:
            _MORPH = False
    if not _MORPH:
        return []
    fl = (facts or "").lower().replace("ё", "е")
    out = []
    for w in set(re.findall(r"[а-яё]{4,}", (text or "").lower())):
        wn = w.replace("ё", "е")
        if wn in fl or (len(wn) >= 6 and wn[:6] in fl):
            continue
        if not _MORPH.word_is_known(w):
            out.append(w)
    return sorted(out)


# единый стиль текстов канала (решение пользователя 2026-12-02): подмешивается в BASE (вердикт, тревоги, прогноз, обзоры, 2 недели) и в issue.STYLE (выпуски)
STYLE_RULES = (
    "СТИЛЬ ИЗЛОЖЕНИЯ: живой, спокойный, разговорно-деловой, как у адекватного взрослого человека, который говорит по делу. "
    "Без сюсюканья, панибратства и без сухого канцелярита. "
    "СОВЕТЫ И ВЫВОДЫ: практические выводы по погоде нужны, но в нейтральном взрослом ключе. Не используй повелительное наклонение в духе бытовой опеки "
    "(«утепляйтесь», «одевайтесь теплее», «оденьтесь теплее», «берите зонт», «берегите себя»). Вместо поучений давай практическую оценку ситуации: "
    "как погода ощущается на улице, на что обратить внимание при выходе, какие нюансы по ветру, осадкам или состоянию моря; "
    "допустимы мягкие формы вроде «стоит одеться по погоде», «зонт пригодится». "
    "СТРОГО ИЗБЕГАЙ: уменьшительно-ласкательных слов и бытовых штампов («ветерок», «ветерком», «морозец», «солнышко», «погода радует»); "
    "восклицательных знаков; лишних эмодзи-реакций; канцелярских оборотов («отмечается», «наблюдается», «в связи с чем рекомендуется»). "
    "ПОРЯДОК ИЗЛОЖЕНИЯ: сначала небо и осадки, затем температура, затем одной фразой то, как на ощущения влияет ветер; готовых формул не используй, каждый раз формулируй заново. "
    "СОГЛАСОВАННОСТЬ: текст не должен противоречить ни сам себе, ни сводке. Ветер описывай один раз и одинаково во всех частях текста: если он ощутимый, нигде не пиши «безветрие» или «воздух почти не движется». "
    "Для температуры выбирай одно определение («слабый мороз» или «морозно», но не оба сразу). Не повторяй одну мысль разными словами (облачность и прояснения называй один раз). "
    "Время суток определяй по часам: утро 06:00-12:00, день 12:00-17:00, вечер 17:00-23:00, ночь 23:00-06:00 (наблюдения на 17:00 это вечер); слово «ночью» только про ночной период из данных, конец вечерних сумерек это ещё вечер, не ночь. "
    "Не пиши расплывчатое «колеблется от … до …»: дай диапазон числами или одну точную формулировку. Без поэтических оборотов. "
    "НАПРАВЛЕНИЕ ВЕТРА никогда не сокращай, пиши полностью словами: северный, северо-восточный, восточный, юго-восточный, южный, юго-западный, "
    "западный, северо-западный. Если в данных направление дано буквами (С, СВ, В, ЮВ, Ю, ЮЗ, З, СЗ), расшифруй его; сокращений вроде «СВ», «ЮЗ», «С-В» в тексте быть не должно. "
    "ПОРЫВЫ: слово «сильнейший» допустимо только для порыва от 25 м/с; в остальных случаях пиши «самый сильный порыв». "
    "НАЗВАНИЯ РАЙОНОВ: «Таирова» не склоняется (жилмассив): только «на Таирова», никогда «в Таирове» и «на Таирове». "
    "Слово «центр» без уточнения звучит жёстко: пиши «в центре города» или «на метеостанциях в центре города». ")

# слова и обороты, запрещённые стилем канала (проверяются после генерации; при нарушении модель получает отказ с причиной)
STYLE_BANNED = ("утепляйт", "одевайтесь", "оденьтесь", "берите зонт", "возьмите зонт", "берегите", "ветерк", "морозец", "морозц", "солнышк",
                "окончательная темнота", "окончательно стемнеет", "окончательно стемнело", "полная темнота", "погода радует", "погоду радует", "порадует", "отмечается", "наблюдается", "рекомендуется", "воздух почти не движется")
_ABBR_RE = re.compile(r"(?<![А-Яа-яЁёA-Za-z-])(?:ССВ|ВСВ|ВЮВ|ЮЮВ|ЮЮЗ|ЗЮЗ|ЗСЗ|ССЗ|СВ|СЗ|ЮВ|ЮЗ|С-В|С-З|Ю-В|Ю-З)(?![А-Яа-яЁёA-Za-z-])")
_ABBR1_RE = re.compile(r"(?:ветер|ветра|ветром)\s+[СЮЗ](?![А-Яа-яЁё])")


def _style_probs_base(text):
    """Нарушения стиля канала: восклицания, запретные обороты, сокращённое направление ветра."""
    probs = []
    low = (text or "").lower()
    if "!" in (text or ""):
        probs.append("восклицательные знаки недопустимы")
    for w in STYLE_BANNED:
        if w in low:
            probs.append("запрещённый стилем оборот: " + w)
    if _ABBR_RE.search(text or "") or _ABBR1_RE.search(text or ""):
        probs.append("направление ветра нельзя сокращать (пиши «северо-восточный», а не «СВ»)")
    return probs


_PLURAL_NOUNS = r"(осадки|дожди|ливни|снегопады|заморозки|порывы|облака|тучи|грозы)"
_GRAMMAR = [
    (re.compile(r"\b(пройд[её]т|пойд[её]т|будет|ожидается|выпадет|начн[её]тся|закончится|прекратится|возможен|появится|сохранится|усилится)\s+" + _PLURAL_NOUNS + r"\b", re.I),
     "слово во множественном числе, согласуй глагол («пройдут осадки», «ожидаются осадки», а не «пройдёт осадки»)"),
    (re.compile(r"\b(ночами|по ночам|днями|по дням|вечерами|по вечерам)\b", re.I),
     "не пиши «ночами», «по ночам», «днями»: пиши «ночью», «днём», «вечером»"),
    (re.compile(r"сильнейш", re.I),
     "«сильнейший» допустимо только для порыва от 25 м/с: пиши «самый сильный порыв»"),
    (re.compile(r"\bв\s+центре\b(?!\s+(?:города|циклона|антициклона))|(?<![.!?]\s)(?<!^)\bЦентр(?:е|а|у)?\b(?!\s+(?:города|циклона|антициклона))"),
     "не пиши просто «в центре»/«Центр»: пиши «в центре города» или «на метеостанциях в центре города»"),
]


def grammar_probs(text):
    return [msg for rx, msg in _GRAMMAR if rx.search(text or "")]


def style_probs(text):
    probs = _style_probs_base(text) + grammar_probs(text)
    if not _summer() and re.search(r"прохладн", text.lower()):
        probs.append("слово «прохладный» вне лета не используй: пиши «холодный», «холодно»")
    return probs


def check(text, facts, max_len, dark=False, extra_banned=()):
    """Проблемы короткого текста: новые числа, запретные слова, теги, длина, время словами."""
    probs = []
    if not text:
        return ["пусто"]
    if len(text) > max_len:
        probs.append("длиннее %d знаков" % max_len)
    bad = sorted(nums(text) - nums(facts) - {"0", "00"})
    if bad:
        probs.append("числа, которых нет в сводке: " + ", ".join(bad))
    low = text.lower()
    for w in BANNED_WORDS:
        if w in low:
            probs.append("запретное слово: " + w)
    for w in extra_banned:
        if w in low:
            probs.append("в этом тексте нельзя писать «%s»" % w)
    if dark:
        for w in DARK_WORDS:
            if w in low:
                probs.append("сейчас тёмное время суток, нельзя писать про «%s»" % w)
    if re.search(r"<[^>]+>", text):
        probs.append("HTML-теги недопустимы")
    if re.search(r"(одного|одному|двух|двум|трёх|трём|четырёх|четырём|пяти|шести|семи|восьми|девяти|десяти)\s+час|\b(полдень|полночь)\b", low):
        probs.append("время словами вместо цифр")
    probs += style_probs(text)
    ty = typos(text, facts)
    if ty:
        probs.append("возможна опечатка в словах: " + ", ".join(ty))
    return probs


def _ask(system, prompt, field, facts, max_len, log, dark=False, extra_banned=()):
    global PURPOSE
    PURPOSE = field
    if not have_model() and not CALLER:
        log("ai: нет ключей моделей")
        return None
    p = prompt
    for attempt in (1, 2):
        try:
            art, model = CALLER(system, p) if CALLER else smart_call(system, p)
        except Exception as e:
            log("ai: ошибка моделей: %s" % e)
            return None
        txt = fix_text(str(art.get(field, "")).strip())
        probs = check(txt, facts, max_len, dark, extra_banned)
        log_detail({"kind": "check", "field": field, "model": model, "ok": not probs, "probs": probs[:6], "text": txt[:500], "attempt": attempt})
        if not probs:
            if ERRS:
                log("ai: запасной вариант (%s)" % "; ".join(ERRS))
            log("ai: %s ok (%s, %d знаков, осталось %s с)" % (field, model, len(txt), "?" if left() is None else int(left())))
            note_model(model, field, txt)
            return txt
        log("ai: %s отклонён (%s): %s" % (field, model, "; ".join(probs)))
        p = prompt + "\nПредыдущий вариант отклонён: %s. Исправь и верни только JSON." % "; ".join(probs)
    return None


BASE = ("Ты редактор Telegram-канала «Погода в Одессе». Без кликбейта. " + STYLE_RULES +
        "ПРАВИЛА ТОЧНОСТИ: используй только факты из сводки, ничего не придумывай, не добавляй чисел и времени, которых нет в сводке (лучше вообще без чисел), "
        "время только цифрами, не упоминай модели, станции, источники и занятия на воде (купание, суда, лодки, пляжи). "
        "Слова «мороз», «морозно», «заморозки» только если температура в сводке ниже 0°; при температуре выше 0° говори «холодно» или «прохладно». "
        "Без обращений к читателям («одесситы», «друзья», «дорогие») и без пожеланий («спокойной ночи», «наслаждайтесь», «хорошего дня»). "
        "Северная окраина и Южная окраина это окраины, не районы города: не называй их районами. "
        "Без HTML и без списков. Согласуй прилагательные с существительными в роде и падеже («ощутимого холода», а не «ощутимой холода»). "
        "Числа с десятыми (5,7) пиши точно, без «около» и «примерно». Градусы: «+5,7°C», «−3°C» (положительные со знаком «+», ноль без знака, с буквой C, без пробела перед знаком градуса, минус знаком «−»). ")


def _wind_phrase(facts):
    """Ветер из строки сводки ГМЦ «💨 северо-западный ветер 3 м/с, ...»: «северо-западный ветер скоростью 3 м/с» или «штиль». None, если нет."""
    m = re.search(r"💨\s*([а-яё-]+ ветер)\s+(\d+)\s*м/с", facts)
    if m:
        return "%s скоростью %s м/с" % (m.group(1), m.group(2))
    if re.search(r"💨\s*штиль", facts):
        return "штиль"
    return None


def verdict(digest_text, recent, log, now_local=None):
    """Фраза-вердикт к сводке ГМЦ. Начало (время, место, температура) и ветер собирает код, остальное пишет ИИ.
    Порядок (решение пользователя 04.12): «На 8:00 на улице +0,4°C, пасмурно, слабая морось, северо-западный ветер скоростью 3 м/с,
    по ощущениям холодно, и на улицу лучше выходить в одежде, которая не промокнет от мороси»."""
    facts = re.sub(r"<[^>]+>", "", digest_text)
    sun, dark = sun_context(now_local) if now_local else ("", False)
    m_t = re.search(r"наблюдения\s+(\d{1,2}):(\d{2})", facts)
    m_c = re.search(r"🌡\s*([-−+]?\d+(?:,\d+)?)\s*°C", facts)
    wind = _wind_phrase(facts)
    prefix = ""
    if m_t and m_c:
        import random
        tv_ = float(m_c.group(1).replace("−", "-").replace("+", "").replace(",", "."))
        ts_ = ("%.1f" % abs(tv_)).replace(".", ",")
        ts_ = "+" + ts_ if tv_ > 0 else ("−" + ts_ if tv_ < 0 else "0")
        prefix = "На %d:%s %s %s°C," % (int(m_t.group(1)), m_t.group(2), random.choice(("за окном", "на улице")), ts_)
    start = ("Начало фразы уже готово: «%s». Напиши ТОЛЬКО продолжение после запятой (с маленькой буквы), без повтора начала и без чисел. " % prefix
             if prefix else "")
    mark = "{ветер}"
    sys_ = BASE + (start + "Напиши ОДНУ фразу-вердикт: что эта погода значит для горожанина прямо сейчас. "
                   "Без эмодзи. Одно предложение строго по порядку: 1) небо и осадки (по облачности и явлениям из сводки); "
                   "2) ровно маркер {ветер} (код сам подставит ветер, сам про ветер не пиши и не указывай его направление и скорость); "
                   "3) «по ощущениям» и одно определение температуры (мороз, холодно, прохладно, тепло, жарко: по правилам выше), не связывай ощущение с ветром; "
                   "4) через «, и» мягкий вывод для выхода на улицу как оценка ситуации, без команд, без слов «поэтому» и «имеет смысл», коротким оборотом («выходя на улицу, стоит одеться по погоде», «зонт пригодится», «одежда, которая не промокнет от мороси»), формулировку каждый раз меняй. "
                   "Пример продолжения: «пасмурно, слабая морось, {ветер}, по ощущениям холодно, и на улицу лучше выходить в одежде, которая не промокнет от мороси». "
                   "Без слов «однако», «из-за», «вследствие» и без цепочек причин. Формат ответа: только JSON {\"verdict\": \"...\"}.")
    pr = "СВОДКА:\n%s\n" % facts
    if sun:
        pr += "\n%s Учитывай время суток: ночью не пиши про солнце и свет, небо описывай только по облачности из сводки (облачность убывает: «проясняется», растёт: «затягивается»).\n" % sun
    if recent:
        pr += "\nНедавние вердикты (не повторяй слова и конструкции):\n- " + "\n- ".join(recent[-6:]) + "\n"
    wlen = len(wind) if wind else 0
    limit = 190 - len(prefix) - wlen + len(mark)
    tail = _ask(sys_, pr + "\nВерни только JSON.", "verdict", facts, limit, log, dark, ("поэтому", "имеет смысл", "подобрать"))
    if not tail:
        return None
    tail = tail.strip()
    if prefix:
        if tail.lower().startswith(prefix.lower()):
            tail = tail[len(prefix):].strip()
        tail = tail[:1].lower() + tail[1:]
    if mark in tail:
        tail = tail.replace(mark, wind) if wind else re.sub(r"\s*,?\s*" + re.escape(mark) + r"\s*,?", ",", tail, count=1).replace(",,", ",")
    elif wind:
        k = tail.find("по ощущениям")
        tail = (tail[:k] + wind + ", " + tail[k:]) if k > 0 else (wind + ", " + tail)
    tail = re.sub(r"\s+,", ",", tail).replace(",,", ",")
    return (prefix + " " + tail) if prefix else tail


def alert_line(alert_text, log, recent=None):
    """Короткая практическая строка к тревоге (до 170 знаков).
    Порывы <8 м/с: строки нет. 8-10 м/с: про тактильный дискомфорт, без «сдует/деревья/балконы».
    От 10 м/с: можно про незакреплённые предметы, балконы, осторожность у деревьев и конструкций."""
    facts = re.sub(r"<[^>]+>", "", alert_text)
    m = re.search(r"Порывы ветра до ([\d]+(?:[.,]\d+)?)", facts)
    g = float(m.group(1).replace(",", ".")) if m else None
    if g is not None and g < 8.0:
        return None
    extra = ()
    wind_rule = ""
    if g is not None and g < 10.0:
        extra = ("дерев", "балкон", "сдует", "унесёт", "унесет", "упасть", "упад", "конструкц", "рекламн", "подоконник", "ветк", "предмет")
        wind_rule = ("Порывы 8-10 м/с неопасны, но ветер ощутим и неприятен: пиши про тактильный дискомфорт (дует, холоднее ощущается, "
                     "против ветра идти неприятно) и ничего не говори о падении или уносе предметов, деревьях, балконах. ")
    elif g is not None:
        wind_rule = "Порывы от 10 м/с: можно отметить, что незакреплённые предметы на балконах лучше убрать, а рядом с деревьями и конструкциями стоит быть внимательнее. "
    mr = re.findall(r"(\d+(?:[.,]\d+)?)\s*мм/ч", facts)
    rmax = max(float(x.replace(",", ".")) for x in mr) if mr else None
    if rmax is not None and rmax < 7.6:
        extra = tuple(extra) + ("ливен", "ливн", "проливн", "промочит", "промокн", "потоп", "стен")
        wind_rule += "Дождь по данным слабый или умеренный (до 7 мм/ч): не называй его ливнем и не пиши, что он быстро промочит одежду. "
    elif rmax is not None and rmax < 30.0:
        extra = tuple(extra) + ("очень сильн", "стена воды", "потоп")
        wind_rule += "Дождь сильный, но не экстремальный: слова «очень сильный» и «потоп» не используй. "
    sys_ = BASE + ("Дан пост-предупреждение. Напиши ОДНУ короткую практическую строку до 170 знаков: как ситуация ощущается на улице и на что обратить внимание при выходе, строго по фактам поста; без команд и поучений. "
                   + wind_rule + "Без запугивания и без повторения поста: не начинай с пересказа заголовка (например, «Осадки прекратились, но…»), сразу практическая оценка. Формат ответа: только JSON {\"advice\": \"...\"}.")
    pr = "ПОСТ-ПРЕДУПРЕЖДЕНИЕ:\n%s\n" % facts
    if recent:
        pr += "\nНедавние советы (не повторяй их и не повторяй одни и те же предметы советов):\n- " + "\n- ".join(recent[-6:]) + "\n"
    extra = tuple(extra) + ("в порывах",)   # «с порывами», не «в порывах» (замечание пользователя 08.12)
    return _ask(sys_, pr + "\nВерни только JSON.", "advice", facts, 190, log, False, extra)
