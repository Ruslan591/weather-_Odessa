# -*- coding: utf-8 -*-
"""Общий слой Gemini для канала: вердикт к сводке ГМЦ и практическая строка к тревогам.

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


def log_request(model, status):
    """Каждое обращение к Gemini в журнал (время UTC, модель, назначение, статус): по нему считаем расход суточной квоты (20 запросов на модель)."""
    try:
        with open(USAGE_LOG, "a", encoding="utf-8") as f:
            f.write(json.dumps({"ts": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), "model": model, "purpose": PURPOSE, "status": status}, ensure_ascii=False) + "\n")
    except Exception:
        pass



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
        for attempt in (1, 2):
            rem = left()
            if rem is not None and rem < 10:
                raise RuntimeError("бюджет времени исчерпан (%s)" % (last or "нет ответа"))
            body = {"contents": [{"parts": [{"text": prompt}]}], "systemInstruction": {"parts": [{"text": system}]},
                    "generationConfig": {"responseMimeType": "application/json"}}
            if thinking:
                body["generationConfig"]["thinkingConfig"] = thinking
            url = "https://generativelanguage.googleapis.com/v1beta/models/%s:generateContent?key=%s" % (model, key)
            try:
                req = urllib.request.Request(url, data=json.dumps(body).encode(), headers={"Content-Type": "application/json"}, method="POST")
                with urllib.request.urlopen(req, timeout=min(per_try, rem) if rem else per_try) as r:
                    resp = json.loads(r.read().decode())
                log_request(model, 200)
                parts = resp["candidates"][0]["content"]["parts"]
                return json.loads("".join(p.get("text", "") for p in parts if not p.get("thought"))), model
            except urllib.error.HTTPError as e:
                last = "%s HTTP %s" % (model, e.code)
                log_request(model, e.code)
                try:
                    raw = e.read().decode("utf-8", "ignore")
                except Exception:
                    raw = ""
                ebody = raw.lower()
                if e.code == 429:
                    last += " " + quota_info(raw)
                ERRS.append(last)
                if e.code == 429 and ("quota" in ebody or "billing" in ebody):
                    break   # ждать бесполезно, следующая модель цепочки
                if e.code == 429 and attempt == 1:   # минутный лимит: один повтор; 5xx не повторяем (каждый запрос тратит квоту 20/сутки), идём к следующей модели
                    time.sleep(5)
                    continue
                break
            except Exception as e:
                last = "%s %s" % (model, str(e)[:100])
                log_request(model, "ERR")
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


def claude_json(model, max_tokens=1500):
    """Фабрика CALLER для Claude: возвращает функцию (system, prompt) -> (dict, model)."""
    def call(system, prompt):
        key = anthropic_key()
        if not key:
            raise RuntimeError("нет ANTHROPIC_API_KEY")
        rem = left()
        body = {"model": model, "max_tokens": max_tokens, "system": system, "messages": [{"role": "user", "content": prompt}]}
        req = urllib.request.Request("https://api.anthropic.com/v1/messages", data=json.dumps(body).encode(), method="POST",
                                     headers={"x-api-key": key, "anthropic-version": "2023-06-01", "content-type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=min(90, rem) if rem else 90) as r:
                resp = json.loads(r.read().decode())
        except urllib.error.HTTPError as e:
            raise RuntimeError("%s HTTP %s %s" % (model, e.code, e.read().decode("utf-8", "ignore")[:160]))
        txt = "".join(b.get("text", "") for b in resp.get("content", []) if b.get("type") == "text")
        u = resp.get("usage", {})
        USAGE.append((model, u.get("input_tokens", 0), u.get("output_tokens", 0)))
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


def smart_call(system, prompt):
    """Порядок моделей: Gemini 4 Hydrogen, затем 3.8 Flash, затем 3.5 Flash; если квота/сбой и в .env CHANNEL_CLAUDE_FALLBACK=true, то Claude Haiku 5.5 (копейки);
    затем Gemini 2.5 Flash (качество ниже). Без флага Claude не используется и ничего не тратится."""
    key = gemini_key()
    errs = []
    del ERRS[:]
    if key:
        try:
            # gemini-4-hydrogen отвечает на бесплатной квоте ключа (проверено 25.11.2026), текст богаче; затем 3.5 flash
            return gemini_json(system, prompt, key, per_try=90, chain=[("gemini-4-hydrogen", None), ("gemini-3.8-flash", {"thinkingLevel": "low"}), ("gemini-3.5-flash", {"thinkingLevel": "low"})])
        except Exception as e:
            errs.append(str(e)[:80])
            ERRS.append(str(e)[:120])
    if env_flag("CHANNEL_CLAUDE_FALLBACK"):
        try:
            return claude_json("claude-haiku-5-5")(system, prompt)
        except Exception as e:
            errs.append(str(e)[:80])
    if key:
        try:
            return gemini_json(system, prompt, key, chain=[("gemini-2.5-flash", None)])
        except Exception as e:
            errs.append(str(e)[:80])
    raise RuntimeError("; ".join(errs) or "нет моделей")


def nums(t):
    return set(x.replace(".", ",") for x in re.findall(r"\d+(?:[.,]\d+)?", t))


def sun_times(day):
    """Восход и закат в Одессе (приближение NOAA) для даты day (aware datetime Киев). Возвращает (восход, закат) aware."""
    import math
    from datetime import datetime, timedelta, timezone
    lat, lon = 46.48, 30.72
    n = day.timetuple().tm_yday
    g = 2 * math.pi / 365 * (n - 1)
    eq = 229.18 * (0.000075 + 0.001868 * math.cos(g) - 0.032077 * math.sin(g) - 0.014615 * math.cos(2 * g) - 0.040849 * math.sin(2 * g))
    dec = 0.006918 - 0.399912 * math.cos(g) + 0.070257 * math.sin(g) - 0.006758 * math.cos(2 * g) + 0.000907 * math.sin(2 * g)
    la = math.radians(lat)
    ha = math.degrees(math.acos(math.cos(math.radians(90.833)) / (math.cos(la) * math.cos(dec)) - math.tan(la) * math.tan(dec)))
    base = datetime(day.year, day.month, day.day, tzinfo=timezone.utc)
    rise = base + timedelta(minutes=720 - 4 * (lon + ha) - eq)
    sset = base + timedelta(minutes=720 - 4 * (lon - ha) - eq)
    return rise.astimezone(day.tzinfo), sset.astimezone(day.tzinfo)


def sun_context(now_local):
    """Фраза для промпта: что за окном сейчас. Возвращает (текст, тёмное_время)."""
    from datetime import timedelta
    rise, sset = sun_times(now_local)
    if now_local < rise - timedelta(minutes=40) or now_local > sset + timedelta(minutes=40):
        phase, dark = "на улице ночь", True
    elif now_local < rise + timedelta(minutes=30):
        phase, dark = "рассвет", False
    elif now_local > sset - timedelta(minutes=40):
        phase, dark = "сумерки, вечер", False
    else:
        phase, dark = "светлое время суток", False
    return "Сейчас %s местного времени: %s (сегодня восход %s, закат %s)." % (now_local.strftime("%H:%M"), phase, rise.strftime("%H:%M"), sset.strftime("%H:%M")), dark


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
            probs.append("для такой силы ветра нельзя писать про «%s»" % w)
    if dark:
        for w in DARK_WORDS:
            if w in low:
                probs.append("сейчас тёмное время суток, нельзя писать про «%s»" % w)
    if re.search(r"<[^>]+>", text):
        probs.append("HTML-теги недопустимы")
    if re.search(r"(одного|одному|двух|двум|трёх|трём|четырёх|четырём|пяти|шести|семи|восьми|девяти|десяти)\s+час|\b(полдень|полночь)\b", low):
        probs.append("время словами вместо цифр")
    ty = typos(text, facts)
    if ty:
        probs.append("возможна опечатка в словах: " + ", ".join(ty))
    return probs


def _ask(system, prompt, field, facts, max_len, log, dark=False, extra_banned=()):
    global PURPOSE
    PURPOSE = field
    key = gemini_key()
    if not key and not CALLER:
        log("ai: нет ключа Gemini")
        return None
    p = prompt
    for attempt in (1, 2):
        try:
            art, model = CALLER(system, p) if CALLER else smart_call(system, p)
        except Exception as e:
            log("ai: Gemini ошибка: %s" % e)
            return None
        txt = str(art.get(field, "")).strip()
        probs = check(txt, facts, max_len, dark, extra_banned)
        if not probs:
            if ERRS:
                log("ai: запасной вариант (%s)" % "; ".join(ERRS))
            log("ai: %s ok (%s, %d знаков, осталось %s с)" % (field, model, len(txt), "?" if left() is None else int(left())))
            return txt
        log("ai: %s отклонён (%s): %s" % (field, model, "; ".join(probs)))
        p = prompt + "\nПредыдущий вариант отклонён: %s. Исправь и верни только JSON." % "; ".join(probs)
    return None


BASE = ("Ты редактор Telegram-канала «Погода в Одессе». Голос: умный, тёплый, живой одессит-метеоролог, без канцелярита и штампов, без кликбейта. "
        "ПРАВИЛА ТОЧНОСТИ: используй только факты из сводки, ничего не придумывай, не добавляй чисел и времени, которых нет в сводке (лучше вообще без чисел), "
        "время только цифрами, не упоминай модели, станции, источники и занятия на воде (купание, суда, лодки, пляжи). "
        "Слова «мороз», «морозно», «заморозки» только если температура в сводке ниже 0°; при температуре выше 0° говори «холодно» или «прохладно». "
        "Тон нейтрально-журналистский, спокойный и точный; без обращений к читателям («одесситы», «друзья», «дорогие»), без пожеланий («спокойной ночи», «наслаждайтесь», «хорошего дня»), без восклицаний и сюсюканья. "
        "Северная окраина и Южная окраина это окраины, не районы города: не называй их районами. "
        "Без HTML и без списков. ")


def verdict(digest_text, recent, log, now_local=None):
    """Фраза-вердикт к сводке ГМЦ (до 140 знаков)."""
    facts = re.sub(r"<[^>]+>", "", digest_text)
    sun, dark = sun_context(now_local) if now_local else ("", False)
    sys_ = BASE + ("Напиши ОДНУ фразу-вердикт до 140 знаков: что эта погода значит для горожанина прямо сейчас. "
                   "Допустим один эмодзи в начале. Пиши простым разговорным русским: одно короткое предложение, максимум две мысли "
                   "(небо и осадки; ветер или температура), без слов «однако», «из-за», «вследствие» и без цепочек причин с «ощущается». "
                   "Совет, если нужен, одним глаголом в конце («оденьтесь теплее»). Формат ответа: только JSON {\"verdict\": \"...\"}.")
    pr = "СВОДКА:\n%s\n" % facts
    if sun:
        pr += "\n%s Учитывай время суток: ночью не пиши про солнце и свет, небо описывай только по облачности из сводки (облачность убывает: «проясняется», растёт: «затягивается»).\n" % sun
    if recent:
        pr += "\nНедавние вердикты (не повторяй слова и конструкции):\n- " + "\n- ".join(recent[-6:]) + "\n"
    return _ask(sys_, pr + "\nВерни только JSON.", "verdict", facts, 160, log, dark)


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
                     "трудно идти против ветра, поднять воротник или капюшон, придержать шапку) и ничего не говори о падении или уносе предметов, деревьях, балконах. ")
    elif g is not None:
        wind_rule = "Порывы от 10 м/с: можно напомнить убрать незакреплённые предметы с балкона и быть осторожнее рядом с деревьями и конструкциями. "
    sys_ = BASE + ("Дан пост-предупреждение. Напиши ОДНУ короткую практическую строку до 170 знаков: что делать горожанину прямо сейчас, строго по фактам поста. "
                   + wind_rule + "Без запугивания и без повторения поста: не начинай с пересказа заголовка (например, «Осадки прекратились, но…»), сразу практический совет. Формат ответа: только JSON {\"advice\": \"...\"}.")
    pr = "ПОСТ-ПРЕДУПРЕЖДЕНИЕ:\n%s\n" % facts
    if recent:
        pr += "\nНедавние советы (не повторяй их и не повторяй одни и те же предметы советов):\n- " + "\n- ".join(recent[-6:]) + "\n"
    return _ask(sys_, pr + "\nВерни только JSON.", "advice", facts, 190, log, False, extra)
