#!/usr/bin/env python3
"""Trial: one crypto pair, full data + 2 pictures to Haiku. No orders are placed."""
import json, time, base64, io, urllib.request, urllib.error
from PIL import Image, ImageDraw, ImageFont
SYM, M = "NEAR", "claude-haiku-5-5"
key = next(l.split("=", 1)[1].strip().strip("\"'") for l in open("/opt/weather-pipeline/repo/.env")
           if l.startswith("ANTHROPIC_API_KEY="))

def get(url):
    return json.load(urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"}), timeout=30))

def kl(sym, tf, n):
    now = time.time() * 1000
    k = get("https://api.binance.com/api/v3/klines?symbol=%sUSDT&interval=%s&limit=%d" % (sym, tf, n + 1))
    return [(x[0], float(x[1]), float(x[2]), float(x[3]), float(x[4]), float(x[5])) for x in k if x[6] < now][-n:]

def txt(k):
    return "time_utc,open,high,low,close,volume\n" + "\n".join(
        "%s,%g,%g,%g,%g,%d" % (time.strftime("%m-%d %H:%M", time.gmtime(x[0] / 1000)), *x[1:]) for x in k)

def ema(v, n):
    out, e = [], v[0]
    for x in v:
        e += (x - e) * 2 / (n + 1)
        out.append(e)
    return out

def atr(k):
    tr = [max(b[2] - b[3], abs(b[2] - a[4]), abs(b[3] - a[4])) for a, b in zip(k, k[1:])][-14:]
    return sum(tr) / len(tr)

def rsi(k):
    d = [b[4] - a[4] for a, b in zip(k, k[1:])]
    up = sum(max(x, 0) for x in d[:14]) / 14
    dn = sum(max(-x, 0) for x in d[:14]) / 14
    for x in d[14:]:
        up, dn = (up * 13 + max(x, 0)) / 14, (dn * 13 + max(-x, 0)) / 14
    return 100 - 100 / (1 + up / dn) if dn else 100

def chart(k, show, title, levels, emas):
    W, H, R, T = 1500, 800, 110, 40
    closes = [x[4] for x in k]
    lines = [(ema(closes, n)[-show:], c) for n, c in emas]
    k = k[-show:]
    lo, hi = min(x[3] for x in k), max(x[2] for x in k)
    pad = (hi - lo) * 0.05
    lo, hi = lo - pad, hi + pad
    vmax = max(x[5] for x in k)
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
        d.line([(x, y(b[2])), (x, y(b[3]))], fill=col)
        d.rectangle([x - step * 0.35, y(max(b[1], b[4])), x + step * 0.35, max(y(min(b[1], b[4])), y(max(b[1], b[4])) + 1)], fill=col)
        d.rectangle([x - step * 0.35, H - 25 - b[5] / vmax * 110, x + step * 0.35, H - 25], fill=col)
        if i % (len(k) // 6) == 0:
            d.text((x, H - 22), time.strftime("%d.%m %H:%M", time.gmtime(b[0] / 1000)), fill=(180, 180, 180), font=f)
    for vals, col in lines:
        d.line([(i * step + step / 2, y(v)) for i, v in enumerate(vals)], fill=col, width=2)
    d.line([(0, y(k[-1][4])), (W - R, y(k[-1][4]))], fill=(120, 200, 255))
    d.text((W - R + 8, y(k[-1][4]) - 10), "%g" % k[-1][4], fill=(120, 200, 255), font=f)
    d.text((10, 8), title, fill=(255, 255, 255), font=f)
    return im

d1, h4, h1, m15, m5 = kl(SYM, "1d", 120), kl(SYM, "4h", 400), kl(SYM, "1h", 300), kl(SYM, "15m", 200), kl(SYM, "5m", 300)
btc = kl("BTC", "1h", 24)
day = d1[-1]
wk = {}
for x in d1:
    wk.setdefault(time.strftime("%G-%V", time.gmtime(x[0] / 1000)), []).append(x)
weeks = [wk[w] for w in sorted(wk)]
pw = weeks[-2]
month = [x for x in d1 if time.gmtime(x[0] / 1000)[:2] == time.gmtime()[:2]]
levels = [("day H", day[2]), ("day L", day[3]), ("week H", max(x[2] for x in pw)), ("week L", min(x[3] for x in pw))]
sw = []
for i in range(len(h4) - 120, len(h4) - 5):
    w = h4[i - 5:i + 6]
    if h4[i][2] == max(x[2] for x in w):
        sw.append("high %g" % h4[i][2])
    if h4[i][3] == min(x[3] for x in w):
        sw.append("low %g" % h4[i][3])
info = []
for name, k in (("1d", d1), ("4h", h4), ("1h", h1), ("15m", m15)):
    c = [x[4] for x in k]
    info.append("%s: ATR14 %.4g, RSI14 %.0f, EMA50 %.5g%s" % (
        name, atr(k), rsi(k), ema(c, 50)[-1], ", EMA200 %.5g" % ema(c, 200)[-1] if len(c) >= 200 else ""))
info.append("prev day H/L/C %g/%g/%g; prev week H/L/C %g/%g/%g; week open %g; month open %s" % (
    day[2], day[3], day[4], levels[2][1], levels[3][1], pw[-1][4], weeks[-1][0][1],
    month[0][1] if month else "n/a"))
info.append("4h swings (last 20 days): " + ", ".join(sw[-10:]))
try:
    pr = get("https://fapi.binance.com/fapi/v1/premiumIndex?symbol=%sUSDT" % SYM)
    oi = get("https://fapi.binance.com/futures/data/openInterestHist?symbol=%sUSDT&period=4h&limit=12" % SYM)
    info.append("funding %.4f%%; open interest 4h (old->new): %s" % (
        float(pr["lastFundingRate"]) * 100, " ".join("%d" % float(x["sumOpenInterest"]) for x in oi)))
except Exception as e:
    info.append("funding/OI: n/a")
    print("fapi error", e)
dp = get("https://api.binance.com/api/v3/depth?symbol=%sUSDT&limit=1000" % SYM)
bid, ask = float(dp["bids"][0][0]), float(dp["asks"][0][0])
bv = sum(float(p) * float(q) for p, q in dp["bids"] if float(p) >= bid * 0.995)
av = sum(float(p) * float(q) for p, q in dp["asks"] if float(p) <= ask * 1.005)
info.append("bid %g ask %g; order book within 0.5%%: bids %d USD, asks %d USD" % (bid, ask, bv, av))
try:
    ev = get("https://nfs.faireconomy.media/ff_calendar_thisweek.json")
    ev = ["%s %s %s" % (e["date"], e["impact"], e["title"]) for e in ev
          if e["country"] == "USD" and e["impact"] in ("High", "Medium", "Holiday") and e["date"][:10] >= time.strftime("%Y-%m-%d")]
    info.append("USD calendar: " + ("; ".join(ev[:8]) or "no events left in this week's feed"))
except Exception as e:
    info.append("USD calendar: n/a")

imgs = [chart(h4, 200, SYM + "USDT 4h, UTC, EMA50 (blue) EMA200 (orange), volume", levels, [(50, (80, 140, 255)), (200, (255, 150, 40))]),
        chart(m5, 120, SYM + "USDT 5m, UTC, EMA50 (blue), volume", levels, [(50, (80, 140, 255))])]
content = []
for i, im in enumerate(imgs):
    im.save("/tmp/haiku_trial_%d.png" % i)
    b = io.BytesIO()
    im.save(b, "PNG")
    content.append({"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": base64.b64encode(b.getvalue()).decode()}})
data = "\n\n".join(["1D\n" + txt(d1[-30:]), "4H\n" + txt(h4[-60:]), "1H\n" + txt(h1[-24:]), "15M\n" + txt(m15[-32:]),
                    "BTCUSDT 1H\n" + txt(btc), "INFO\n" + "\n".join(info)])
Q = """Плановый разбор NEARUSDT (Binance), сейчас %s UTC. Картинки: 4h и 5m. Ниже цифры.
Комиссия 0.1%% за сторону. Стоп не ближе 0.5%% от входа, цель не меньше стопа. Заявки: buy_limit, sell_limit, buy_stop, sell_stop (не больше одной каждого вида); если входов нет, список пуст.
Ответь только JSON: {"view":"1-2 предложения","orders":[{"type":"","entry":0,"stop":0,"take":0,"why":"коротко"}],"used":["что из присланного реально повлияло"],"not_used":["что не повлияло"],"need_more":["чего не хватило"]}. Тексты по-русски.

%s""" % (time.strftime("%Y-%m-%d %H:%M", time.gmtime()), data)
content.append({"type": "text", "text": Q})

out = {}
for effort in ("medium", "low"):
    body = {"model": M, "max_tokens": 10000, "output_config": {"effort": effort},
            "messages": [{"role": "user", "content": content}]}
    req = urllib.request.Request("https://api.anthropic.com/v1/messages", data=json.dumps(body).encode(),
                                 headers={"x-api-key": key, "anthropic-version": "2023-06-01", "content-type": "application/json"})
    t = time.time()
    try:
        r = json.load(urllib.request.urlopen(req, timeout=200))
    except urllib.error.HTTPError as e:
        print("HTTP", e.code, e.read().decode()[:600])
        continue
    out[effort] = r
    print("=== effort", effort, "sec", int(time.time() - t), "usage", r["usage"]["input_tokens"], r["usage"]["output_tokens"], r.get("stop_reason"))
    print("".join(b.get("text", "") for b in r["content"]), flush=True)
open("/tmp/haiku_trial.json", "w").write(json.dumps(out, ensure_ascii=False))
open("/tmp/haiku_trial_q.txt", "w").write(Q)
print("price now", get("https://api.binance.com/api/v3/ticker/price?symbol=NEARUSDT")["price"])
small = imgs[0].resize((900, 480), Image.LANCZOS)
small.save("/tmp/haiku_trial_small.jpg", quality=72)
