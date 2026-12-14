"""Shared helpers: GitHub API, URL parsing, catalog walking. Stdlib only."""
import json, os, re, subprocess, time, urllib.error, urllib.parse, urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
CATALOG = DATA / "catalog"
LISTS = ["newly-added-skin", "emote", "trail", "recall", "elimination", "respawn"]


def token():
    t = os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN")
    if not t:
        t = subprocess.run(["gh", "auth", "token"], capture_output=True, text=True).stdout.strip()
    return t


_TOKEN = None


def api(path, retries=3):
    """GET api.github.com; returns parsed JSON, or None for a missing/blocked resource."""
    global _TOKEN
    _TOKEN = _TOKEN or token()
    for attempt in range(retries):
        req = urllib.request.Request("https://api.github.com/" + path, headers={
            "Authorization": "Bearer " + _TOKEN, "Accept": "application/vnd.github+json",
            "User-Agent": "library-tools"})
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            if e.code in (404, 409, 451):
                return None
            if attempt == retries - 1:
                raise
        except (urllib.error.URLError, TimeoutError):
            if attempt == retries - 1:
                raise
        time.sleep(3 * (attempt + 1))


# Repos labelled as adult content are never used.
ADULT = re.compile(r"rated.?[rx]\b|nsfw|nude|naked|18\+|-18-", re.I)


def load(path, default=None):
    p = Path(path)
    data = json.loads(p.read_text(encoding="utf-8-sig")) if p.exists() else default
    if p.name == "sources.json" and data:
        data = {repo: s for repo, s in data.items() if not ADULT.search(repo)}
    return data


def save(path, obj, indent=1):
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(obj, ensure_ascii=False, indent=indent, sort_keys=True) + "\n", encoding="utf-8")


def parse(url):
    """GitHub file URL -> (repo, path), or None. Catalog links all use the default branch."""
    u = urllib.parse.urlsplit(url)
    parts = [urllib.parse.unquote(x) for x in u.path.strip("/").split("/")]
    if u.netloc == "github.com" and len(parts) > 4 and parts[2] in ("raw", "blob"):
        rest = parts[3:]
    elif u.netloc == "raw.githubusercontent.com" and len(parts) > 3:
        rest = parts[2:]
    else:
        return None
    if rest[:2] == ["refs", "heads"]:
        rest = rest[2:]
    return "/".join(parts[:2]), "/".join(rest[1:])


def raw_url(repo, path, ref="HEAD"):
    return f"https://raw.githubusercontent.com/{repo}/{ref}/" + urllib.parse.quote(path)


def entries():
    """Yield (kind, label, holder_dict) for every package reference in the catalog."""
    for h in load(CATALOG / "heroes.json"):
        hero = h["heroInfo"]["name"]
        names = {s["id"]: s["name"] for s in h["skins"]}
        for d in h.get("defaultSkins") or []:
            yield "skin", f"{hero} / {names.get(d['skinInfo'], '?')}", d
        for g in h.get("skinToSkin") or []:
            for s in g:
                yield "s2s", f"{hero} / {names.get(s['skinInfo'], '?')} (skin-to-skin)", s
    for l in LISTS:
        for c in load(CATALOG / f"{l}.json"):
            if c.get("sc"):
                yield l, c.get("title") or c.get("name", "?"), c
