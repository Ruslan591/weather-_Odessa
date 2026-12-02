#!/usr/bin/env python3
"""Расход Gemini по журналу gemini_usage.jsonl: запросы, ошибки, токены, оценка стоимости по платному тарифу.
Ежесуточный отчёт в служебный канал (WEATHER_TG_ADMIN_CHAT_ID в tg.env) шлёт weather_tg_channel.main через maybe_report().
Ручной запуск: python3 weather_tg_usage.py [--yesterday] [--send]   (без флагов: с последнего сброса квоты до сейчас, только печать)"""
import json
import os
import sys
import urllib.parse
import urllib.request
from collections import defaultdict
from datetime import datetime, timedelta, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
LOG = os.path.join(HERE, "gemini_usage.jsonl")
ENV_FILE = os.path.join(HERE, "tg.env")
REPORT_HOUR_KYIV = 11   # квота сбрасывается в 00:00 по Тихому океану (около 10:00 по Киеву), отчёт за прошедшие сутки позже


def price(model, when):
    """USD за 1M токенов (вход, выход) по ai.google.dev/pricing на 2026-12-02; None если цена не проверена."""
    promo = when < datetime(2027, 1, 1, tzinfo=timezone.utc)
    if model == "gemini-4-hydrogen":
        return (1.50, 7.50)
    if model in ("gemini-3.8-flash", "gemini-3.5-flash", "gemini-3.6-flash"):   # gemini-3.5-flash отвечает как gemini-3.6-flash
        return (0.75, 3.75) if promo else (1.50, 7.50)
    if model == "gemini-3.5-flash-lite":
        return (0.30, 2.50)
    return None


def day_bounds(now, back):
    """Границы суток квоты (00:00 по Тихому океану) в UTC: back=0 с последнего сброса до сейчас, back=1 вчерашние сутки целиком."""
    from zoneinfo import ZoneInfo
    pt = ZoneInfo("America/Los_Angeles")
    n = now.astimezone(pt)
    start = n.replace(hour=0, minute=0, second=0, microsecond=0) - timedelta(days=back)
    end = now if back == 0 else start + timedelta(days=1)
    return start.astimezone(timezone.utc), end.astimezone(timezone.utc), start


def load(start, end):
    rows = []
    try:
        with open(LOG, encoding="utf-8") as f:
            for line in f:
                try:
                    r = json.loads(line)
                    t = datetime.strptime(r["ts"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
                except Exception:
                    continue
                if start <= t < end:
                    r["_t"] = t
                    rows.append(r)
    except FileNotFoundError:
        pass
    return rows


def fmt_n(n):
    return "{:,}".format(int(n)).replace(",", " ")


def build(now, back=0):
    start, end, pt_start = day_bounds(now, back)
    rows = load(start, end)
    title = "📊 Gemini: расход квоты за %s" % pt_start.strftime("%d.%m") if back else "📊 Gemini: расход с последнего сброса квоты (на %s UTC)" % now.strftime("%H:%M")
    if not rows:
        return title + "\nЗапросов в журнале нет."
    per = defaultdict(lambda: defaultdict(int))     # модель -> статус -> число
    tok = defaultdict(lambda: [0, 0, 0])            # модель -> [запросов с токенами, вход, выход]
    purp = defaultdict(lambda: [0, 0, 0])           # назначение -> [ответов, вход, выход]
    cost = 0.0
    unknown = set()
    for r in rows:
        m, st = r.get("model", "?"), str(r.get("status"))
        per[m][st] += 1
        if st == "200":
            p = purp[r.get("purpose") or "?"]
            p[0] += 1
            if r.get("in") is not None:
                i, o = int(r.get("in") or 0), int(r.get("out") or 0) + int(r.get("think") or 0)
                t = tok[m]
                t[0] += 1
                t[1] += i
                t[2] += o
                p[1] += i
                p[2] += o
                pr = price(m, r["_t"])
                if pr:
                    cost += i * pr[0] / 1e6 + o * pr[1] / 1e6
                else:
                    unknown.add(m)
    lines = [title, ""]
    for m in sorted(per):
        s = per[m]
        errs = ", ".join("%s: %d" % (k, s[k]) for k in sorted(s) if k != "200")
        l = "<b>%s</b>: ответов %d" % (m, s.get("200", 0))
        if errs:
            l += "; ошибки %s" % errs
        t = tok.get(m)
        if t and t[0]:
            l += "\n    токены: вход %s, выход (с рассуждением) %s, в среднем %s и %s на ответ" % (fmt_n(t[1]), fmt_n(t[2]), fmt_n(t[1] / t[0]), fmt_n(t[2] / t[0]))
        lines.append(l)
    if purp:
        lines.append("")
        lines.append("<b>По назначению</b> (ответов, токенов на ответ вход/выход):")
        for k in sorted(purp, key=lambda x: -purp[x][0]):
            a = purp[k]
            avg = " (в среднем %s / %s)" % (fmt_n(a[1] / a[0]), fmt_n(a[2] / a[0])) if a[1] else ""
            lines.append("%s: %d%s" % (k, a[0], avg))
    n_tok = sum(t[0] for t in tok.values())
    n_ok = sum(1 for r in rows if str(r.get("status")) == "200")
    lines.append("")
    if n_tok:
        lines.append("Оценка по платному тарифу: ≈ $%.3f за период (%d ответов с учтёнными токенами из %d)." % (cost, n_tok, n_ok))
        if back:
            lines.append("В месяц при таком расходе ≈ $%.1f." % (cost * 30))
        if unknown:
            lines.append("Цена не проверена: %s." % ", ".join(sorted(unknown)))
    else:
        lines.append("Токены в журнал пишутся с 2026-12-02, по этому периоду их нет.")
    return "\n".join(lines)


def tg_send(env, chat_id, text):
    data = urllib.parse.urlencode({"chat_id": chat_id, "text": text, "parse_mode": "HTML", "disable_notification": "true",
                                   "disable_web_page_preview": "true"}).encode()
    url = "https://api.telegram.org/bot%s/sendMessage" % env["WEATHER_TG_TOKEN"]
    try:
        with urllib.request.urlopen(urllib.request.Request(url, data=data), timeout=20) as r:
            return bool(json.loads(r.read().decode()).get("ok"))
    except Exception:
        return False


def maybe_report(env, state, lnow, log):
    """Раз в сутки около 11:00 по Киеву: отчёт за прошедшие сутки квоты в служебный канал. Нет WEATHER_TG_ADMIN_CHAT_ID: ничего не делает."""
    chat = env.get("WEATHER_TG_ADMIN_CHAT_ID")
    if not chat or "WEATHER_TG_TOKEN" not in env:
        return
    if lnow.hour != REPORT_HOUR_KYIV or lnow.minute < 5:
        return
    key = lnow.strftime("%Y-%m-%d")
    if state.get("usage_report") == key:
        return
    text = build(lnow.astimezone(timezone.utc), back=1)
    if tg_send(env, chat, text):
        state["usage_report"] = key
        log("служебный отчёт по расходу Gemini отправлен")
    else:
        log("служебный отчёт по расходу Gemini НЕ отправлен")


def _env():
    env = {}
    try:
        with open(ENV_FILE, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line and not line.startswith("#") and "=" in line:
                    k, v = line.split("=", 1)
                    env[k.strip()] = v.strip().strip('"').strip("'")
    except FileNotFoundError:
        pass
    return env


if __name__ == "__main__":
    a = set(sys.argv[1:])
    text = build(datetime.now(timezone.utc), back=1 if "--yesterday" in a else 0)
    print(text)
    if "--send" in a:
        e = _env()
        if e.get("WEATHER_TG_ADMIN_CHAT_ID") and tg_send(e, e["WEATHER_TG_ADMIN_CHAT_ID"], text):
            print("[отправлено в служебный канал]")
        else:
            print("[НЕ отправлено: нет WEATHER_TG_ADMIN_CHAT_ID или ошибка Telegram]")
