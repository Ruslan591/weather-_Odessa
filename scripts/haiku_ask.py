#!/usr/bin/env python3
import json, base64, urllib.request, urllib.error
key = next(l.split("=", 1)[1].strip().strip("\"'") for l in open("/opt/weather-pipeline/repo/.env")
           if l.startswith("ANTHROPIC_API_KEY="))
img = open("/tmp/haiku_chart.jpg", "rb").read()
Q = """Ты будешь искать входы на форексе и крипте. Ордера ставит бот, риск и объём тоже контролирует он.
От тебя нужны анализ и уровни цифрами. Заявки можно в обе стороны: buy limit, sell limit, buy stop, sell stop, у каждой вход, стоп и цель.

Приложен пример графика (USDJPY, 1h, около месяца). График ты будешь получать картинкой, и с ней мы можем присылать цифры и всё, что понадобится.

Сейчас сделку не предлагай. Ответь, что тебе нужно вместе с картинкой:
1. Что из этой картинки ты читаешь уверенно, а что нет (назови честно, какая у тебя погрешность по цене).
2. Какие цифры приложить: какие таймфреймы, сколько свечей, какие поля.
3. Какие индикаторы и прочие данные нужны. Раздели на обязательные и желательные. Не проси того, что не повлияет на твоё решение.
4. Какой должна быть сама картинка: таймфрейм, длина истории, что на ней нарисовать и что убрать.
5. Как часто и по какому событию тебя вызывать.
Отвечай по-русски, коротко и по пунктам."""
body = {"model": "claude-haiku-5-5", "max_tokens": 8000, "messages": [{"role": "user", "content": [
    {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg", "data": base64.b64encode(img).decode()}},
    {"type": "text", "text": Q}]}]}
req = urllib.request.Request("https://api.anthropic.com/v1/messages", data=json.dumps(body).encode(),
                             headers={"x-api-key": key, "anthropic-version": "2023-06-01", "content-type": "application/json"})
try:
    r = json.load(urllib.request.urlopen(req, timeout=180))
except urllib.error.HTTPError as e:
    raise SystemExit("HTTP %s %s" % (e.code, e.read().decode()[:600]))
open("/tmp/haiku_answer.json", "w").write(json.dumps(r, ensure_ascii=False))
print("".join(b.get("text", "") for b in r["content"]))
print("---", r["model"], r.get("stop_reason"), json.dumps(r["usage"]))
