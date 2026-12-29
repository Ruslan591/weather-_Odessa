# -*- coding: utf-8 -*-
"""Озвучка постов канала (решения пользователя 08.12.2026): ведущий Gemini 3.8 TTS, голос случайный из списка (без «уверенного мужского» Orus),
запасной Edge TTS (голос Светлана). Озвучиваются утренний и вечерний выпуски и обзоры; аудио уходит отдельным постом после текста.
Текст для озвучки готовит weather_tg_radio.tts_text (числа, единицы, даты словами). Любой сбой озвучки не мешает текстовому посту.

  python3 weather_tg_tts.py --test файл.txt [--engine gemini|edge] [--out файл.mp3]
"""
import base64
import json
import os
import random
import re
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from array import array

import weather_tg_ai as ai
import weather_tg_radio as radio
import weather_tg_uk as uk

GEMINI_MODELS = ["gemini-3.8-flash-lite-tts", "gemini-3.8-flash-tts", "gemini-3.1-flash-tts-preview"]   # цепочка: при лимите (429) следующая модель, у каждой свой бесплатный лимит
GEMINI_MODEL = GEMINI_MODELS[0]
LAST_MODEL = None   # какая модель озвучила последний текст (для лога)
GEMINI_VOICES = ["Charon", "Gacrux", "Sulafat", "Schedar"]   # информативный муж., зрелый жен., тёплый жен., ровный
GEMINI_BLOCK = "gemini-tts"
STYLE = ""   # 09.12: стилевая инструкция «Прочитай как опытный диктор…» модель читала вслух; манеру задаёт сам голос
EDGE_BIN = "/opt/weather-tg/tts/venv/bin/edge-tts"
EDGE_VOICE = "ru-RU-SvetlanaNeural"
EDGE_VOICE_UK = "uk-UA-PolinaNeural"
CHUNK = 3000
MIN_CHARS = 400
CPS_MAX = 17.5   # знаков в секунду: нормальная озвучка 13,5–15; выше 17,5 значит модель пропустила часть текста (13.12: «Послезавтра» не прочитан, 20 зн/с)
CPS_MIN = 9.0    # ниже: растянутая озвучка с долгими паузами/мусором


def voice_text(html):
    """Текст поста для озвучки: без раскрывающегося блока «Подробно», ссылок и подвала, числа словами."""
    t = html.split("<blockquote")[0]
    lines = [ln for ln in t.split("\n") if "href=" not in ln and "t.me/" not in ln and not ln.strip().startswith(("🔗", "#"))]
    return radio.tts_text(ai.degc("\n".join(lines)), decimals=True)


def _chunks(text):
    out, cur = [], ""
    for para in re.split(r"\n\s*\n", text):
        if cur and len(cur) + len(para) + 2 > CHUNK:
            out.append(cur)
            cur = para
        else:
            cur = (cur + "\n\n" + para) if cur else para
    if cur:
        out.append(cur)
    return out


def _clean_tail(pcm, rate, cut_ms=150, fade_ms=100):
    """Gemini TTS в конце фрагмента иногда оставляет щелчок/скрежет: срезаем последние cut_ms и плавно гасим fade_ms."""
    a = array("h")
    a.frombytes(pcm[: len(pcm) // 2 * 2])
    n = len(a) - int(rate * cut_ms / 1000)
    if n < rate:
        return a.tobytes()
    a = a[:n]
    f = min(int(rate * fade_ms / 1000), n)
    for i in range(f):
        a[n - f + i] = int(a[n - f + i] * (1 - (i + 1) / f))
    return a.tobytes()


def _to_mp3(pcm, rate):
    p = subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "s16le", "-ar", str(rate), "-ac", "1", "-i", "pipe:0", "-b:a", "96k", "-f", "mp3", "pipe:1"],
                       input=pcm, capture_output=True, timeout=120)
    if p.returncode != 0 or not p.stdout:
        raise RuntimeError("ffmpeg: %s" % p.stderr[-200:].decode("utf-8", "replace"))
    return p.stdout


def mp3_seconds(mp3):
    """Длительность mp3 в секундах (ffprobe) или None."""
    try:
        with tempfile.NamedTemporaryFile(suffix=".mp3") as f:
            f.write(mp3)
            f.flush()
            r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "default=nw=1:nk=1", f.name], capture_output=True, text=True, timeout=30)
            return float(r.stdout.strip())
    except Exception:
        return None


def speech_ok(text, mp3, log):
    """Озвучка не должна быть заметно короче/длиннее текста: иначе модель пропустила абзац и ролик рассинхронизируется."""
    dur = mp3_seconds(mp3)
    if not dur:
        return True
    cps = len(text) / dur
    if cps > CPS_MAX or cps < CPS_MIN:
        log("озвучка: подозрительная скорость %.1f зн/с (%d знаков, %.1f с), повтор" % (cps, len(text), dur))
        return False
    return True


def gemini_tts(text, voice, log):
    """Весь текст озвучивается одной моделью (чтобы тембр не менялся посреди ролика); при лимите, отсутствии модели или сбое пробуем следующую."""
    global LAST_MODEL
    errs = []
    for model in GEMINI_MODELS:
        try:
            mp3 = _gemini_tts_model(text, voice, log, model)
            LAST_MODEL = model
            if errs:
                log("озвучка: %s; озвучила %s" % ("; ".join(errs), model))
            return mp3
        except RuntimeError as e:
            errs.append("%s: %s" % (model, str(e)[:60]))
            if "лимит" not in str(e) and "404" not in str(e) and "400" not in str(e):
                raise
    raise RuntimeError("Gemini TTS лимит (429): " + "; ".join(errs))


def _gemini_tts_model(text, voice, log, model):
    key = ai.gemini_key()
    if not key:
        raise RuntimeError("нет ключа Gemini")
    pcm, rate = b"", 24000
    for chunk in _chunks(text):
        body = {"contents": [{"parts": [{"text": STYLE + chunk}]}],
                "generationConfig": {"responseModalities": ["AUDIO"], "speechConfig": {"voiceConfig": {"prebuiltVoiceConfig": {"voiceName": voice}}}}}
        url = "https://generativelanguage.googleapis.com/v1beta/models/%s:generateContent" % model
        data = None
        for attempt in range(2):
            try:
                rq = urllib.request.Request(url, data=json.dumps(body).encode(), headers={"x-goog-api-key": key, "Content-Type": "application/json"})
                with urllib.request.urlopen(rq, timeout=150) as r:
                    data = json.loads(r.read().decode())
                break
            except urllib.error.HTTPError as e:
                eb = e.read().decode("utf-8", "replace")[:160].replace("\n", " ")
                if e.code == 429 or "quota" in eb.lower():
                    raise RuntimeError("Gemini TTS лимит (429)")
                if e.code >= 500 and attempt == 0:
                    time.sleep(3)
                    continue
                raise RuntimeError("Gemini TTS HTTP %s %s" % (e.code, eb))
        try:
            part = data["candidates"][0]["content"]["parts"][0]["inlineData"]
        except Exception:
            raise RuntimeError("Gemini TTS без звука: %s" % json.dumps(data)[:160])
        m = re.search(r"rate=(\d+)", part.get("mimeType", ""))
        rate = int(m.group(1)) if m else 24000
        pcm += _clean_tail(base64.b64decode(part["data"]), rate) + b"\x00\x00" * int(rate * 0.4)
    return _to_mp3(pcm, rate)


def edge_voice(text):
    return EDGE_VOICE_UK if re.search("[іїєІЇЄ]", text) else EDGE_VOICE


def edge_tts(text, log):
    if not os.path.exists(EDGE_BIN):
        raise RuntimeError("edge-tts не установлен")
    last = ""
    for attempt in range(2):
        with tempfile.TemporaryDirectory() as d:
            src, out = os.path.join(d, "t.txt"), os.path.join(d, "o.mp3")
            open(src, "w", encoding="utf-8").write(text)
            try:
                subprocess.run([EDGE_BIN, "--voice", edge_voice(text), "--file", src, "--write-media", out], capture_output=True, timeout=70, check=True)
                if os.path.getsize(out) > 10000:
                    return open(out, "rb").read()
            except subprocess.CalledProcessError as e:
                last = (e.stderr or b"")[-120:].decode("utf-8", "replace").replace("\n", " ")
            except Exception as e:
                last = type(e).__name__
        time.sleep(3)
    raise RuntimeError("Edge TTS: %s" % last)


# ударения, которые голос ставит неверно (знак ударения идёт только в озвучку, на экране и в постах текст прежний)
STRESS = [("Котовск", "Кото\u0301вск"), ("Котовськ", "Кото\u0301вськ")]


def synthesize(text, log, engine=None, rng=None):
    """-> (mp3, движок, голос) или None."""
    rng = rng or random
    for a, b in STRESS:
        text = text.replace(a, b)
    errs = []
    if engine in (None, "gemini") and not ai.env_flag("CHANNEL_TTS_GEMINI_OFF"):
        bu = ai.blocked_until(GEMINI_BLOCK)
        if bu > time.time() and engine is None:
            errs.append("Gemini TTS пропущен (блок ещё %d мин)" % (int((bu - time.time()) // 60) + 1))
        else:
            v = rng.choice(GEMINI_VOICES)
            try:
                mp3 = gemini_tts(text, v, log)
                if not speech_ok(text, mp3, log):   # пропущенный абзац: одна повторная попытка другим голосом
                    v2 = rng.choice([x for x in GEMINI_VOICES if x != v] or GEMINI_VOICES)
                    mp3b = gemini_tts(text, v2, log)
                    if speech_ok(text, mp3b, log):
                        return mp3b, "gemini", v2
                    raise RuntimeError("Gemini TTS пропускает текст (скорость вне нормы дважды)")
                return mp3, "gemini", v
            except Exception as e:
                errs.append(str(e)[:140])
                if "лимит" in str(e) or "429" in str(e):
                    ai.set_block(GEMINI_BLOCK, time.time() + 1800)   # лимит исчерпан у всех моделей цепочки
                else:
                    ai.set_block(GEMINI_BLOCK, time.time() + 300)
    if engine in (None, "edge"):
        try:
            return edge_tts(text, log), "edge", edge_voice(text)
        except Exception as e:
            errs.append(str(e)[:140])
    log("озвучка не получилась: %s" % "; ".join(errs))
    return None


def send_audio(env, mp3, caption, title, silent):
    b = "----wtg%d" % int(time.time() * 1000)
    parts = []
    for k, v in (("chat_id", env["WEATHER_TG_CHAT_ID"]), ("caption", caption), ("parse_mode", "HTML"), ("title", title), ("performer", uk.html("Погода Одессы")),
                 ("disable_notification", "true" if silent else "false")):
        parts.append(("--%s\r\nContent-Disposition: form-data; name=\"%s\"\r\n\r\n%s\r\n" % (b, k, v)).encode())
    parts.append(("--%s\r\nContent-Disposition: form-data; name=\"audio\"; filename=\"weather.mp3\"\r\nContent-Type: audio/mpeg\r\n\r\n" % b).encode() + mp3 + b"\r\n")
    parts.append(("--%s--\r\n" % b).encode())
    req = urllib.request.Request("https://api.telegram.org/bot%s/sendAudio" % env["WEATHER_TG_TOKEN"], data=b"".join(parts),
                                 headers={"Content-Type": "multipart/form-data; boundary=" + b})
    try:
        with urllib.request.urlopen(req, timeout=90) as r:
            return json.loads(r.read().decode()).get("ok", False)
    except urllib.error.HTTPError as e:
        return "HTTP %s %s" % (e.code, e.read()[:160].decode("utf-8", "replace"))
    except Exception as e:
        return type(e).__name__


def speak(env, html_text, title, silent, log, force=False):
    """Озвучить пост и отправить аудио следующим сообщением. Никогда не бросает исключений. Выключатель: CHANNEL_VOICE=true в .env."""
    try:
        if not (force or ai.env_flag("CHANNEL_VOICE")):
            return False
        text = voice_text(html_text)
        if len(text) < MIN_CHARS:
            log("озвучка: %s слишком короткий (%d знаков), пропущен" % (title, len(text)))
            return False
        t0 = time.time()
        if uk.on():
            text = "\n".join(uk.html(text).split("\n"))
        res = synthesize(text, log)
        if not res:
            return False
        mp3, engine, voice = res
        ok = send_audio(env, mp3, uk.html("🎧 <b>Озвучка:</b> %s" % title), uk.html(title.capitalize()), silent)
        log("озвучка: %s, %s %s, %d знаков, %d КБ, %.0f с, отправлено: %s" % (title, engine, voice, len(text), len(mp3) // 1024, time.time() - t0, ok))
        return ok is True
    except Exception as e:
        log("озвучка: сбой %s: %s" % (type(e).__name__, str(e)[:140]))
        return False


if __name__ == "__main__":
    a = sys.argv[1:]
    if "--test" in a:
        src = a[a.index("--test") + 1]
        eng = a[a.index("--engine") + 1] if "--engine" in a else None
        out = a[a.index("--out") + 1] if "--out" in a else "test.mp3"
        res = synthesize(open(src, encoding="utf-8").read(), print, eng)
        if res:
            open(out, "wb").write(res[0])
            print("ok", res[1], res[2], len(res[0]), "->", out)
        else:
            sys.exit(1)
