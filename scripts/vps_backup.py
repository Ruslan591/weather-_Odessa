#!/usr/bin/env python3
"""Encrypted VPS backup to private GitHub releases. Usage: vps_backup.py [backup|verify]"""
import glob, hashlib, json, os, shutil, sqlite3, subprocess, sys, time, urllib.request

REPO = "ruslan591/vps-backup"
BASE = "/var/lib/vps-backup"
WORK = BASE + "/work"
PASS = "/etc/vps-backup/pass"
SNAR = BASE + "/weather.snar"
KEEP_DAILY = 7
WEATHER = ["opt/weather-pipeline/cases", "opt/weather-pipeline/testcases_synoptic"]
WREPO = "/opt/weather-pipeline/repo"
TOKEN = [l.split("=", 1)[1].strip() for l in open("/etc/vps-github-bridge/token") if l.startswith("GITHUB_TOKEN=")][0]

def log(*a):
    print(time.strftime("%Y-%m-%d %H:%M:%S"), *a, flush=True)

def req(url, method="GET", data=None, headers=None, raw=False):
    h = {"Authorization": "Bearer " + TOKEN, "Accept": "application/vnd.github+json"}
    h.update(headers or {})
    r = urllib.request.urlopen(urllib.request.Request(url, data=data, headers=h, method=method), timeout=900)
    if raw:
        return r
    body = r.read()
    return json.loads(body) if body else {}

API = "https://api.github.com/repos/" + REPO

def pack(name, tar_args):
    out = WORK + "/" + name + ".tar.gz.gpg"
    tar = subprocess.Popen(["tar", "cf", "-"] + tar_args, stdout=subprocess.PIPE)
    gz = subprocess.Popen(["gzip", "-1"], stdin=tar.stdout, stdout=subprocess.PIPE)
    gpg = subprocess.Popen(["gpg", "--batch", "--yes", "--pinentry-mode", "loopback", "--symmetric",
                            "--cipher-algo", "AES256", "--passphrase-file", PASS, "-o", out], stdin=gz.stdout)
    tar.stdout.close(); gz.stdout.close()
    rc = (gpg.wait(), gz.wait(), tar.wait())
    if rc[0] or rc[1] or rc[2] > 1:
        raise RuntimeError("pack %s failed %s" % (name, rc))
    return out

def sha(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()

def release(tag):
    try:
        return req(API + "/releases/tags/" + tag)
    except urllib.error.HTTPError as e:
        if e.code != 404:
            raise
        return req(API + "/releases", "POST", json.dumps({"tag_name": tag, "name": tag}).encode())

def upload(rel, path):
    name = os.path.basename(path)
    for a in req(API + "/releases/%d/assets" % rel["id"]):
        if a["name"] == name:
            req(API + "/releases/assets/%d" % a["id"], "DELETE")
    url = rel["upload_url"].split("{")[0] + "?name=" + name
    with open(path, "rb") as f:
        a = req(url, "POST", f, {"Content-Type": "application/octet-stream",
                                 "Content-Length": str(os.path.getsize(path))})
    if a.get("size") != os.path.getsize(path) or a.get("digest") not in (None, "sha256:" + sha(path)):
        raise RuntimeError("upload check failed for " + name)
    log("uploaded", name, a["size"])

def snapshot_dbs():
    dst_root = WORK + "/db"
    n = 0
    for root, dirs, files in os.walk("/opt"):
        dirs[:] = [d for d in dirs if d not in ("venv", ".git", "unified-monitoring-agent")]
        for f in files:
            if f.endswith((".db", ".sqlite", ".sqlite3")):
                src = os.path.join(root, f); dst = dst_root + src
                os.makedirs(os.path.dirname(dst), exist_ok=True)
                try:
                    a = sqlite3.connect("file:" + src + "?mode=ro", uri=True, timeout=60)
                    b = sqlite3.connect(dst)
                    a.backup(b); a.close(); b.close(); n += 1
                except sqlite3.Error as e:
                    log("db copy as file", src, e); shutil.copy2(src, dst)
    log("databases", n)

def system_info():
    d = WORK + "/info"; os.makedirs(d)
    cmds = {"dpkg.txt": "dpkg --get-selections", "services.txt": "systemctl list-unit-files --state=enabled",
            "crontab_root.txt": "crontab -l", "crontab_ubuntu.txt": "crontab -l -u ubuntu",
            "crontab_tbot.txt": "crontab -l -u tbot"}
    for v in glob.glob("/opt/*/venv"):
        cmds["pip_%s.txt" % v.split("/")[2]] = v + "/bin/pip freeze"
    for n, c in cmds.items():
        with open(d + "/" + n, "w") as f:
            subprocess.run(c, shell=True, stdout=f, stderr=subprocess.STDOUT)

def repo_local_files():
    """Files of the weather clone that are not in git (state lives only on disk)."""
    git = ["git", "-c", "safe.directory=" + WREPO, "-C", WREPO]
    out = b""
    for c in (["ls-files", "-z", "--others"], ["ls-files", "-z", "--modified"]):
        out += subprocess.run(git + c, stdout=subprocess.PIPE, check=True).stdout
    skip = ("data/blocks/tmp/", "data/blocks_gemini/tmp/", "__pycache__")
    names = sorted({p for p in out.decode("utf-8", "surrogateescape").split("\0")
                    if p and not any(s in p for s in skip) and os.path.exists(WREPO + "/" + p)})
    path = WORK + "/repo_files.lst"
    with open(path, "wb") as f:
        for p in names:
            f.write((WREPO[1:] + "/" + p).encode("utf-8", "surrogateescape") + b"\0")
    log("untracked/modified repo files", len(names))
    return path

def backup():
    shutil.rmtree(WORK, ignore_errors=True); os.makedirs(WORK)
    day = time.strftime("%Y%m%d", time.gmtime())
    snapshot_dbs(); system_info(); lst = repo_local_files()
    ex = ["--exclude=" + x for x in ("venv", "__pycache__", "cache", "*_cache", ".cache", ".npm", ".git",
          "*.db", "*.db-wal", "*.db-shm", "*.db-journal", "*.sqlite", "*.sqlite3",
          "opt/weather-pipeline/repo", "opt/unified-monitoring-agent", "etc/vps-backup") + tuple(WEATHER)]
    paths = [p for p in ("opt", "etc", "home", "root", "usr/local/bin", "usr/local/sbin") if os.path.exists("/" + p)]
    files = [pack("system-" + day, ["-C", "/"] + ex + paths),
             pack("repo-local-" + day, ["-C", "/", "--null", "-T", lst]),
             pack("db-" + day, ["-C", WORK, "db", "info"])]
    rel = release("daily-" + day)
    for f in files:
        upload(rel, f); os.remove(f)
    # weather archive: full once, then only new files
    full = not os.path.exists(SNAR)
    tmp = WORK + "/weather.snar"
    if not full:
        shutil.copy(SNAR, tmp)
    name = "weather-full-" + day if full else "weather-inc-" + day
    f = pack(name, ["-C", "/", "--listed-incremental=" + tmp] + [w for w in WEATHER if os.path.exists("/" + w)])
    upload(release(name), f)
    shutil.move(tmp, SNAR)
    old = sorted((r for r in req(API + "/releases?per_page=100") if r["tag_name"].startswith("daily-")),
                 key=lambda r: r["tag_name"], reverse=True)[KEEP_DAILY:]
    for r in old:
        req(API + "/releases/%d" % r["id"], "DELETE")
        req(API + "/git/refs/tags/" + r["tag_name"], "DELETE")
    shutil.rmtree(WORK)
    log("BACKUP OK")

def verify():
    """Download the newest backup from GitHub, decrypt and test it."""
    d = BASE + "/verify"; shutil.rmtree(d, ignore_errors=True); os.makedirs(d)
    rels = req(API + "/releases?per_page=100")
    daily = max((r for r in rels if r["tag_name"].startswith("daily-")), key=lambda r: r["tag_name"])
    weather = [r for r in rels if r["tag_name"].startswith("weather-")]
    for r in [daily] + weather:
        for a in r["assets"]:
            p = d + "/" + a["name"]
            res = req(a["url"], headers={"Accept": "application/octet-stream"}, raw=True)
            with open(p, "wb") as f:
                shutil.copyfileobj(res, f, 1 << 20)
            tgz = p[:-4]
            subprocess.run(["gpg", "--batch", "--yes", "--quiet", "--pinentry-mode", "loopback",
                            "--passphrase-file", PASS, "-o", tgz, "-d", p], check=True)
            x = d + "/x/" + a["name"].split(".")[0]; os.makedirs(x)
            subprocess.run(["tar", "xzf", tgz, "-C", x], check=True)
            count = sum(len(fs) for _, _, fs in os.walk(x))
            log("restored", a["name"], "files", count)
            os.remove(p); os.remove(tgz)
    bad = 0; n = 0
    for root, _, files in os.walk(d + "/x"):
        for f in files:
            if f.endswith((".db", ".sqlite", ".sqlite3")):
                c = sqlite3.connect(os.path.join(root, f)); n += 1
                if c.execute("pragma quick_check").fetchone()[0] != "ok":
                    bad += 1; log("BAD db", f)
                c.close()
    log("db checked", n, "bad", bad)
    shutil.rmtree(d)
    log("VERIFY OK" if not bad else "VERIFY FAILED")

if __name__ == "__main__":
    os.umask(0o077); os.makedirs(BASE, exist_ok=True)
    import fcntl
    lock = open(BASE + "/lock", "w"); fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    try:
        verify() if sys.argv[1:] == ["verify"] else backup()
    except Exception as e:
        log("FAILED", type(e).__name__, e); sys.exit(1)
