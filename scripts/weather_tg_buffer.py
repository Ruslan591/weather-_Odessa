#!/usr/bin/env python3
"""Публикация ролика в TikTok через Buffer API. Ключ BUFFER_API_KEY из .env (не печатать и не коммитить)."""
import base64
import json
import os
import urllib.error
import urllib.request

API = "https://api.buffer.com"
UPLOAD = "https://uploads.buffer.com/uploads"
TAGS = "#погодаодесса #одесса #прогнозпогоды"
TAGS_KIND = {"weekend": "#погодаодесса #одесса #погоданавыходные #прогнозпогоды", "week": "#погодаодесса #одесса #погодананеделю #прогнозпогоды"}


def caption(title, kind):
    import weather_tg_uk as uk
    t = title.strip()
    s = "%s\n%s" % (t[:1].upper() + t[1:], TAGS_KIND.get(kind, TAGS))
    if uk.on():
        head, tags = s.rsplit("\n", 1)
        s = "%s\n%s" % (uk.html(head), uk.L(tags))
    return s


def _send(req, timeout):
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read())
    except urllib.error.HTTPError as e:
        raise RuntimeError("Buffer HTTP %d: %s" % (e.code, e.read().decode("utf-8", "replace")[:200]))


def _gql(key, query, variables=None):
    req = urllib.request.Request(API, data=json.dumps({"query": query, "variables": variables or {}}).encode(),
                                 headers={"Authorization": "Bearer " + key, "Content-Type": "application/json", "User-Agent": "weather-odessa/1.0"})
    r = _send(req, 60)
    if r.get("errors"):
        raise RuntimeError("Buffer: %s" % r["errors"][0].get("message", "")[:200])
    return r["data"]


def _repo_key(path="/opt/weather-pipeline/repo/.env"):   # ключ лежит в общем .env, а не в tg.env
    try:
        with open(path, encoding="utf-8") as f:
            for line in f:
                if line.startswith("BUFFER_API_KEY="):
                    return line.split("=", 1)[1].strip().strip("\"'")
    except OSError:
        pass
    return None


def publish(env, path, text, draft=False, cover_ms=2500):
    """Загрузить ролик и создать пост (сразу или черновиком). -> id поста. Повторов нет: иначе возможен двойной пост."""
    key = env.get("BUFFER_API_KEY") or _repo_key()
    if not key:
        raise RuntimeError("нет BUFFER_API_KEY")
    org = _gql(key, "{ account { organizations { id } } }")["account"]["organizations"][0]["id"]
    chans = _gql(key, "query($o: OrganizationId!) { channels(input: {organizationId: $o}) { id service isDisconnected } }", {"o": org})["channels"]
    ch = next((c for c in chans if c["service"] == "tiktok" and not c["isDisconnected"]), None)
    if not ch:
        raise RuntimeError("в Buffer нет подключённого TikTok")
    data = open(path, "rb").read()
    b64 = lambda s: base64.b64encode(s.encode()).decode()
    req = urllib.request.Request(UPLOAD, data=data, method="POST", headers={
        "Authorization": "Bearer " + key, "Tus-Resumable": "1.0.0", "Content-Type": "application/offset+octet-stream", "User-Agent": "weather-odessa/1.0",
        "Upload-Length": str(len(data)), "Upload-Metadata": "filename %s,organizationId %s" % (b64("weather.mp4"), b64(org))})
    asset = _send(req, 300)
    inp = {"channelId": ch["id"], "text": text, "schedulingType": env.get("BUFFER_MODE") or "notification", "mode": "shareNow", "assets": [{"video": {"id": asset["id"], "metadata": {"thumbnailOffset": cover_ms}}}],   # обложка: кадр cover_card в начале ролика
          
           "metadata": {"tiktok": {"isAiGenerated": True}}}   # озвучка синтезирована ИИ
    if draft:
        inp["saveToDraft"] = True
    res = _gql(key, "mutation($i: CreatePostInput!) { createPost(input: $i) { ... on PostActionSuccess { post { id status } } ... on MutationError { message } } }", {"i": inp})["createPost"]
    if "post" not in res:
        raise RuntimeError("Buffer: %s" % res.get("message", "пост не создан")[:200])
    return res["post"]["id"]
