#!/usr/bin/env python3
import json, time, urllib.request, urllib.error
key = next(l.split("=", 1)[1].strip().strip("\"'") for l in open("/opt/weather-pipeline/repo/.env")
           if l.startswith("ANTHROPIC_API_KEY="))
H = {"x-api-key": key, "anthropic-version": "2023-06-01", "content-type": "application/json"}
M = "claude-haiku-5-5"

def post(path, body):
    req = urllib.request.Request("https://api.anthropic.com/v1/" + path, data=json.dumps(body).encode(), headers=H)
    try:
        return json.load(urllib.request.urlopen(req, timeout=180))
    except urllib.error.HTTPError as e:
        raise SystemExit("HTTP %s %s" % (e.code, e.read().decode()[:600]))

def rows(tf, n):
    k = json.load(urllib.request.urlopen(
        "https://api.binance.com/api/v3/klines?symbol=NEARUSDT&interval=%s&limit=%d" % (tf, n), timeout=30))
    return "time,open,high,low,close,volume\n" + "\n".join(
        "%s,%g,%g,%g,%g,%d" % (time.strftime("%m-%d %H:%M", time.gmtime(x[0] / 1000)),
                               float(x[1]), float(x[2]), float(x[3]), float(x[4]), float(x[5])) for x in k)

def count(text):
    return post("messages/count_tokens", {"model": M, "messages": [{"role": "user", "content": text}]})["input_tokens"]

per = {tf: count(rows(tf, 100)) for tf in ("1d", "4h", "1h", "15m", "5m", "1m")}
print("TOKENS per 100 rows:", json.dumps(per), flush=True)
per100 = max(per.values())

prev = json.load(open("/tmp/haiku_answer.json"))
answer = "".join(b.get("text", "") for b in prev["content"])
first = ("Ты будешь искать входы на форексе и крипте. Ордера ставит бот, риск контролирует он. Ответ: заявки buy/sell limit/stop "
         "с входом, стопом, целью. График будешь получать картинкой плюс цифры. Что тебе нужно: цифры, индикаторы, картинка, частота вызова?")
Q = """Спасибо. Теперь договоримся окончательно.

Условия:
- Сейчас только крипта (Binance), 9 пар: ETH SOL XRP ZEC NEAR HYPE UNI LTC STRK, BTC ориентиром. Форекс позже.
- Пример графика был наугад: длину, таймфрейм и вид картинки выбираешь ты.
- Цена для тебя: $0.10 за 1M входных токенов, $0.50 за 1M выходных (с размышлением). На счете всего $0.92, и его же тратит другой проект. Экономия важна.
- Замер: 100 свечей OHLCV текстом = около %d токенов. Картинка 1500x800 = около 1570 токенов. Твой прошлый ответ = 2900 выходных токенов.
- Бот умеет считать индикаторы и уровни, рисовать картинку и сам замечать события (проторговка, пробой, подход к уровню или заявке). По нашим замерам суточная проторговка (24 свечи 1h в узком коридоре) бывает порядка 4-5 раз в сутки на все пары.

Вопросы:
1. Нужны ли тебе свечи 5m и 1m? Для какого решения и сколько?
2. Реши, что ты принимаешь: по каждому виду вызова (плановый разбор, вызов по событию, проверка заявки перед входом, сопровождение позиции) перечисли таймфреймы, число свечей цифрами, картинку (что на ней), индикаторы.
3. Сколько раз в сутки каждый вид вызова на все 9 пар. Не обязательно каждую пару каждые 4 часа.
4. Дай два варианта: экономный и полный.
Коротко, таблицами, по-русски. Сделку не предлагай.""" % per100
r = post("messages", {"model": M, "max_tokens": 10000, "messages": [
    {"role": "user", "content": first}, {"role": "assistant", "content": answer}, {"role": "user", "content": Q}]})
open("/tmp/haiku_plan.json", "w").write(json.dumps(r, ensure_ascii=False))
print("".join(b.get("text", "") for b in r["content"]))
print("---", r.get("stop_reason"), r["usage"]["input_tokens"], r["usage"]["output_tokens"])
