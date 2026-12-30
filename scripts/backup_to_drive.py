#!/usr/bin/env python3
"""Termux: copy the VPS backup (GitHub releases of the private repo vps-backup) straight to Google Drive.
First run asks for the GitHub token and the Google client id/secret; later runs only add what is new."""
import json, os, shutil, subprocess, sys, time, urllib.error, urllib.request

API = "https://api.github.com/repos/Ruslan591/vps-backup"
DEST = "gdrive:VPS-backup"
TOKEN_FILE = os.path.expanduser("~/.vps_backup_token")


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a):
        return None                      # the signed download link must be opened without the token


def request(url, token, accept="application/vnd.github+json"):
    req = urllib.request.Request(url, headers={"Authorization": "token " + token, "Accept": accept})
    return urllib.request.build_opener(NoRedirect).open(req, timeout=120)


def releases():
    """Release list; asks for the token when there is none or it no longer works."""
    while True:
        try:
            token = open(TOKEN_FILE).read().strip()
        except OSError:
            token = input("Токен GitHub (ghp_...): ").strip()
        try:
            data = json.load(request(API + "/releases?per_page=100", token))
        except urllib.error.HTTPError as e:
            if e.code not in (401, 403, 404):
                raise
            print("Токен не подходит (%s), нужен действующий." % e.code)
            if os.path.exists(TOKEN_FILE):
                os.remove(TOKEN_FILE)
            continue
        with os.fdopen(os.open(TOKEN_FILE, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as f:
            f.write(token)
        return token, data


def wanted(data):
    """Newest daily copy, newest full weather copy and every increment after it."""
    rel = {r["tag_name"]: r["assets"] for r in data}
    daily = max(t for t in rel if t.startswith("daily-"))
    full = max(t for t in rel if t.startswith("weather-full-"))
    incs = sorted(t for t in rel if t.startswith("weather-inc-") and t[-8:] > full[-8:])
    return [a for t in [daily, full] + incs for a in rel[t]]


def rclone(*args):
    return subprocess.run(["rclone", *args], capture_output=True, text=True)


def setup_drive():
    if "gdrive:" in rclone("listremotes").stdout.split():
        return
    print("\nНастройка Google Диска (один раз). Нужен свой client ID из Google Cloud.")
    cid, secret = input("client ID: ").strip(), input("client secret: ").strip()
    print("Сейчас откроется браузер. Если нет, открой ссылку, которую напечатает rclone.\n")
    r = subprocess.run(["rclone", "config", "create", "gdrive", "drive", "client_id=" + cid,
                        "client_secret=" + secret, "scope=drive.file"], stdout=subprocess.DEVNULL)
    if r.returncode or rclone("lsf", "gdrive:").returncode:
        rclone("config", "delete", "gdrive")
        sys.exit("Google Диск не подключился. Запусти ещё раз.")


def on_drive():
    r = rclone("lsjson", "--files-only", DEST)
    if r.returncode == 3:                # the folder does not exist yet
        return {}
    if r.returncode:
        sys.exit("Не читается Google Диск: " + r.stderr[-400:])
    return {f["Name"]: f["Size"] for f in json.loads(r.stdout)}


def send(a, token):
    """GitHub -> Drive as a stream, nothing is stored on the phone."""
    try:
        url = request(a["url"], token, "application/octet-stream").geturl()
    except urllib.error.HTTPError as e:
        if e.code not in (301, 302):
            raise
        url = e.headers["Location"]
    p = subprocess.Popen(["rclone", "rcat", "--size", str(a["size"]), "--drive-chunk-size", "32M",
                          DEST + "/" + a["name"]], stdin=subprocess.PIPE)
    done, shown = 0, 0
    try:
        with urllib.request.urlopen(url, timeout=120) as src:
            while True:
                block = src.read(1 << 20)
                if not block:
                    break
                p.stdin.write(block)
                done += len(block)
                if time.time() - shown > 2 or done == a["size"]:
                    shown = time.time()
                    print("\r  %d из %d МБ" % (done >> 20, a["size"] >> 20), end="", flush=True)
        p.stdin.close()
        print()
        return p.wait() == 0 and done == a["size"]
    finally:
        if p.poll() is None:
            p.kill()


def main():
    if not shutil.which("rclone"):
        sys.exit("Сначала: pkg install rclone")
    if shutil.which("termux-wake-lock"):
        subprocess.run(["termux-wake-lock"])
    try:
        token, data = releases()
        setup_drive()
        need, have = wanted(data), on_drive()
        todo = [a for a in need if have.get(a["name"]) != a["size"]]
        print("Нужно загрузить: %d файлов, %d МБ" % (len(todo), sum(a["size"] for a in todo) >> 20))
        failed = []
        for a in todo:
            for attempt in (1, 2, 3):
                print("%s (попытка %d)" % (a["name"], attempt))
                try:
                    if send(a, token):
                        break
                except (OSError, urllib.error.URLError) as e:
                    print("\n  ошибка: %s" % str(e)[:200])
                time.sleep(10)
            else:
                failed.append(a["name"])
        have = on_drive()
        missing = [a["name"] for a in need if have.get(a["name"]) != a["size"]]
        if failed or missing:
            sys.exit("Не загрузились: %s\nЗапусти ещё раз, готовые файлы повторно не качаются." % ", ".join(missing or failed))
        for name in set(have) - {a["name"] for a in need}:       # old copies go only after the new ones arrived
            if name.endswith(".tar.gz.gpg"):
                rclone("deletefile", "--drive-use-trash=false", DEST + "/" + name)
        print("Готово: на Диске в папке VPS-backup %d файлов, копия от %s." % (len(need), max(r["tag_name"][-8:] for r in data)))
    finally:
        if shutil.which("termux-wake-unlock"):
            subprocess.run(["termux-wake-unlock"])


if __name__ == "__main__":
    main()
