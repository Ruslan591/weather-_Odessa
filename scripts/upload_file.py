# usage: python3 upload_file.py <local path> <repo path>   (токен моста из /etc/vps-github-bridge/token)
import base64, json, sys, urllib.request
TOK = [l.strip().split("=", 1)[1] for l in open("/etc/vps-github-bridge/token") if l.startswith("GITHUB_TOKEN=")][0]
src, dst = sys.argv[1], sys.argv[2]
url = "https://api.github.com/repos/ruslan591/weather-_Odessa/contents/" + dst
hd = {"Authorization": "token " + TOK, "Accept": "application/vnd.github+json"}
sha = None
try:
    sha = json.load(urllib.request.urlopen(urllib.request.Request(url + "?ref=main", headers=hd)))["sha"]
except Exception:
    pass
body = {"message": "upload " + dst, "content": base64.b64encode(open(src, "rb").read()).decode(), "branch": "main"}
if sha:
    body["sha"] = sha
r = json.load(urllib.request.urlopen(urllib.request.Request(url, data=json.dumps(body).encode(), method="PUT", headers=hd), timeout=300))
print("uploaded", dst, r["commit"]["sha"][:8])
