"""Find new public repos that hold MLBB skin packages and add them to data/discovered.json.

Usage: discover.py [--max-eval N] [--no-code-search] [--no-expand]

Sources of candidates: repo search (several queries, best match and recently updated), topics,
code search on READMEs (if the token allows), other repos of owners already known, forks of good
repos and github links inside their READMEs. A repo is kept only if sampled zips (read by range
request, never downloaded) look like game skin packages. Rejected repos go to data/rejected.json and
are skipped later unless they were pushed again. Entries are only added or refreshed, never removed.
"""
import base64, datetime, sys
from concurrent.futures import ThreadPoolExecutor
from common import *
from inspect_packages import directory

QUERIES = ["mlbb skin", "mobile legends skin", "mlbb script skin", "unity3d mlbb", "skin injector ml", "ml skin zip",
           "mlbb skin injector", "mlbb skin script", "mobile legends skin script", "mobile legends injector",
           "mlbb patch skin", "mlbb skin pack", "mlbb mod skin", "mlbb full effect", "mlbb drone view",
           "mlbb starlight collector", "mlbb skin to skin", "mlbb upgrade skin", "ml skin script", "mlbb resource",
           "mlbb unity3d skin", "mlbb skin android", "ml bang bang skin", "mlbb skin backup", "mlbb emote recall",
           "mlbb skin sc", "mobile legends unity3d", "mlbb skin new update", "skin ml abc", "mlbb painted skin"]
TOPICS = ["mlbb", "mobile-legends", "mlbb-skin", "mobile-legends-skin", "skin-injector", "mlbb-skins", "mlbb-script",
          "mobile-legends-bang-bang", "mlbb-patcher"]
CODE_QUERIES = ["mlbb skin extension:md", "mobile legends skin script extension:md", "mlbb unity3d extension:md"]
RECHECK_DAYS, MIN_SIZE_KB, SAMPLES = 45, 1000, 4
SEARCH_PAUSE = 2.5
# Large, recently pushed repos found by size/date filters (these reach repos whose names say nothing).
SIZE_QUERIES = ["mlbb size:>150000 pushed:>2025-01-01", "skins size:>800000 pushed:>2025-01-01",
                "marksman size:>200000 pushed:>2023-01-01", "assassin size:>200000 pushed:>2023-01-01",
                "upgrade skin size:>200000 pushed:>2023-01-01", "skin injector size:>200000 pushed:>2023-01-01",
                "mage skin size:>200000 pushed:>2023-01-01", "fighter skin size:>200000 pushed:>2023-01-01"]
REPO_RE = re.compile(r"github\.com/([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+)")


def looks_like_skin_pack(pkg):
    """True if a zip directory (from inspect_packages.directory) holds game asset bundles."""
    names = [f[0].lower() for f in (pkg or {}).get("files", [])]
    if not names or any(f in (pkg.get("flags") or []) for f in ("unsafe-path", "encrypted")):
        return False
    bundles = [n for n in names if n.endswith(".unity3d")]
    rooted = [n for n in bundles if n.startswith(("art/", "ui/", "audio/", "astcinpack/")) or "/android/" in n or "hero_" in n]
    return len(rooted) >= 1 and len(rooted) >= len(bundles) / 2


def pick_samples(zips, n=SAMPLES):
    """Spread the samples over the sorted file list (zips = [(path, size)])."""
    zips = sorted(zips)
    if len(zips) <= n:
        return zips
    return [zips[i * (len(zips) - 1) // (n - 1)] for i in range(n)]


def judge_repo(zips, loose, results, novel, fork):
    """-> (keep, reason). results = list of bool for sampled zips; novel = zips not in known sources."""
    if loose >= 20 and not zips:
        return True, "loose unity3d files"
    if not zips:
        return False, "no zips"
    if not results:
        return False, "no readable zips"
    ok = sum(results)
    if ok == 0:
        return False, "sampled zips are not skin packages"
    if ok / len(results) < 0.34:
        return False, "most sampled zips are not skin packages"
    if novel == 0:
        return False, "nothing new (all zip blobs already known)"
    if fork and novel < 3:
        return False, "fork with almost nothing new"
    return True, "ok"


def stale(rej, pushed):
    """A rejected repo is checked again if it was pushed since, or the check is old."""
    if not rej:
        return True
    if pushed and rej.get("pushed_at") != pushed:
        return True
    try:
        return (datetime.date.today() - datetime.date.fromisoformat(rej["checked"])).days > RECHECK_DAYS
    except (KeyError, ValueError):
        return True


def soft(path):
    """api() that returns None instead of raising: a failed call must never stop a run."""
    try:
        return api(path)
    except Exception:
        return None


def search(path):
    """Search API call that waits out rate limits and returns [] when blocked."""
    time.sleep(SEARCH_PAUSE)
    try:
        return api(path, retries=4) or {}
    except Exception as e:
        print("search failed:", path[:60], str(e)[:60], flush=True)
        return {}


def gather(args):
    found = {}   # repo -> source label
    def add(full, why):
        if full and "/" in full:
            found.setdefault(full, why)
    for q in SIZE_QUERIES:
        for sort in ("&sort=updated&order=desc", "&sort=stars&order=desc"):
            for r in (search(f"search/repositories?q={urllib.parse.quote(q)}&per_page=100{sort}").get("items") or []):
                add(r["full_name"], "size:" + q.split(" size")[0]); META[r["full_name"]] = r
    for q in QUERIES:
        for sort in ("", "&sort=updated&order=desc"):
            for page in (1, 2, 3):
                items = search(f"search/repositories?q={urllib.parse.quote(q)}&per_page=100&page={page}{sort}").get("items") or []
                for r in items:
                    add(r["full_name"], "search:" + q + ("+recent" if sort else ""))
                    META[r["full_name"]] = r
                if len(items) < 100:
                    break
    for t in TOPICS:
        for sort in ("", "&sort=updated&order=desc"):
            items = search(f"search/repositories?q=topic:{t}&per_page=100{sort}").get("items") or []
            for r in items:
                add(r["full_name"], "topic:" + t); META[r["full_name"]] = r
    if not args.no_code:
        for q in CODE_QUERIES:
            for page in (1, 2, 3):
                items = search(f"search/code?q={urllib.parse.quote(q)}&per_page=100&page={page}").get("items") or []
                for it in items:
                    add(it["repository"]["full_name"], "code:" + q)
                if len(items) < 100:
                    break
    return found


META = {}
WIDE_CODE = ["raw.githubusercontent.com mlbb zip extension:json", "raw.githubusercontent.com mobile legends skin zip extension:json",
             "github.com raw main skin zip mlbb extension:json", "raw.githubusercontent.com skin zip hero extension:java",
             "raw.githubusercontent.com mlbb skin zip extension:kt", "raw.githubusercontent.com mlbb skin extension:html",
             "mlbb skin zip raw main extension:js", "raw.githubusercontent.com mlbb skin zip extension:md"]
LINK_RE = re.compile(r"(?:raw\.githubusercontent\.com|github\.com)/([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+)/(?:raw|blob|refs|main|master|HEAD)")


def missing_skin_names(limit=60):
    """'Hero Skin' names of skins that have no package in the published catalog."""
    import gzip
    f = ROOT / "dist" / "catalog.json.gz"
    if not f.exists():
        return []
    cat = json.loads(gzip.decompress(f.read_bytes()))
    out = []
    for h in cat["heroes"]:
        have = {d["skinInfo"] for d in h.get("defaultSkins") or [] if d.get("sc")}
        out += [f"{h['heroInfo']['name']} {s['name']}" for s in h["skins"] if s["id"] not in have and s.get("type") not in ("Default Skin", "Basic Skin")]
    return out[:limit]


def gather_wide():
    """One round: code search for JSON lists / injector apps that link to skin zips, plus repo search on missing skin names."""
    found = {}
    for q in WIDE_CODE:
        for page in (1, 2):
            time.sleep(4)   # code search allows 10 per minute
            items = search(f"search/code?q={urllib.parse.quote(q)}&per_page=50&page={page}").get("items") or []
            for it in items[:30]:
                r = it["repository"]["full_name"]; found.setdefault(r, "code:" + q[:30])
                try:
                    c = api(f"repos/{r}/contents/{urllib.parse.quote(it['path'])}") or {}
                    text = base64.b64decode(c.get("content", "")).decode("utf-8", "replace")[:300000] if c.get("encoding") == "base64" else ""
                except Exception:
                    text = ""
                for o, n in LINK_RE.findall(text):
                    found.setdefault(f"{o}/{n}", "link:" + r)
            if len(items) < 50:
                break
    for name in missing_skin_names():
        for r in (search(f"search/repositories?q={urllib.parse.quote(name + ' mlbb skin')}&per_page=15").get("items") or []):
            META[r["full_name"]] = r; found.setdefault(r["full_name"], "missing:" + name)
    return found


def meta_of(repo):
    if repo not in META:
        META[repo] = api(f"repos/{repo}")
    return META[repo]


def owner_repos(owner):
    out = []
    for kind in ("users", "orgs"):
        for page in range(1, 6):
            got = soft(f"{kind}/{owner}/repos?per_page=100&page={page}&sort=pushed") or []
            for r in got:
                META[r["full_name"]] = r; out.append(r["full_name"])
            if len(got) < 100:
                break
        if out:
            break
    return out


def readme_links(repo):
    r = soft(f"repos/{repo}/readme")
    if not r or r.get("encoding") != "base64":
        return []
    text = base64.b64decode(r["content"]).decode("utf-8", "replace")[:200000]
    return sorted({f"{o}/{n[:-4] if n.endswith('.git') else n}" for o, n in REPO_RE.findall(text)
                   if o.lower() not in ("topics", "orgs", "sponsors", "features", "settings", "marketplace")})


def release_zips(repo):
    rels = soft(f"repos/{repo}/releases?per_page=30") or []
    return sum(1 for r in rels for a in r.get("assets", []) if a["name"].lower().endswith(".zip") and a["size"] > 100000)


def evaluate(repo, known_blobs):
    """-> (entry or None, rejection or None)."""
    m = meta_of(repo)
    if not m:
        return None, {"reason": "not found"}
    base = {"pushed_at": m["pushed_at"], "checked": str(datetime.date.today())}
    if m.get("size", 0) < MIN_SIZE_KB:
        return None, {**base, "reason": "too small"}
    tree = api(f"repos/{repo}/git/trees/{urllib.parse.quote(m['default_branch'], safe='')}?recursive=1") or {}
    blobs = [t for t in tree.get("tree", []) if t["type"] == "blob"]
    zips = [t for t in blobs if t["path"].lower().endswith(".zip") and t["size"] > 100000]
    loose = sum(t["path"].lower().endswith(".unity3d") for t in blobs)
    novel = sum(t["sha"] not in known_blobs for t in zips)
    results = []
    for path, size in pick_samples([(t["path"], t["size"]) for t in zips]):
        try:
            results.append(looks_like_skin_pack(directory(raw_url(repo, path), size)))
        except Exception:
            pass
    rel = release_zips(repo) if (zips or loose or m.get("stargazers_count", 0) or not blobs) else 0
    keep, why = judge_repo(zips, loose, results, novel, m.get("fork"))
    if not keep:
        return None, {**base, "reason": why, "release_zips": rel}
    return {"repo": repo, "pushed_at": m["pushed_at"], "zips": len(zips), "unity3d": loose, "size_kb": m["size"],
            "novel": novel, "release_zips": rel, "checked": base["checked"],
            "sample_paths": [t["path"] for t in zips[:3]], "_blobs": [t["sha"] for t in zips]}, None


def safe_evaluate(repo, known_blobs):
    """A GitHub error on one repo must not stop the run: skip it (it is tried again next time)."""
    try:
        return evaluate(repo, known_blobs)
    except Exception as e:
        print("skipped", repo, str(e)[:50], flush=True)
        return None, None


def main():
    class A: pass
    args = A(); argv = sys.argv[1:]
    args.no_code = "--no-code-search" in argv; args.no_expand = "--no-expand" in argv
    limit = int(argv[argv.index("--max-eval") + 1]) if "--max-eval" in argv else 100000
    disc = {e["repo"]: e for e in load(DATA / "discovered.json", [])}
    rej = load(DATA / "rejected.json", {})
    src = load(DATA / "sources.json", {})
    known = {r.lower(): r for r in src} | {r.lower(): r for r in disc}
    known_blobs = {f[1] for s in src.values() for f in s["files"].values()}
    wide = "--wide" in argv
    found = gather_wide() if wide else gather(args)
    print(len(found), "repos from search", flush=True)
    if not args.no_expand and not wide:
        for o in sorted({r.split("/")[0] for r in [*src, *disc]}):
            for r in owner_repos(o):
                found.setdefault(r, "owner:" + o)
    done_expand = set()
    new_found = 0
    for rnd in range(1 if wide else 3):   # candidates can lead to more candidates: forks and README links
        todo = [r for r in found if r not in done_expand and r.lower() not in known and stale(rej.get(r), (META.get(r) or {}).get("pushed_at"))]
        if not todo or limit <= 0:
            break
        todo = todo[:limit]; limit -= len(todo); done_expand |= set(todo)
        print(f"round {rnd}: evaluating {len(todo)}", flush=True)
        with ThreadPoolExecutor(6) as ex:
            res = list(ex.map(lambda r: (r, *safe_evaluate(r, known_blobs)), todo))
        good = []
        for r, e, bad in res:
            # Repos only reached through code search / links must hold 10+ zips; ones found by a missing skin's name any.
            if e and wide and found[r].startswith(("code:", "link:")) and e["zips"] < 10:
                e, bad = None, {"pushed_at": e["pushed_at"], "checked": e["checked"], "reason": "fewer than 10 zips"}
            if e:
                known_blobs |= set(e.pop("_blobs"))
                disc[r] = {**disc.get(r, {}), **e, "found_by": found[r]}; known[r.lower()] = r; good.append(r); new_found += 1
            elif bad:
                rej[r] = bad
        print(f"  kept {len(good)}", flush=True)
        save(DATA / "discovered.json", sorted(disc.values(), key=lambda e: e["pushed_at"], reverse=True), indent=None)
        save(DATA / "rejected.json", rej, indent=None)
        if args.no_expand or wide:
            break
        for r in good:
            for f in (soft(f"repos/{r}/forks?sort=newest&per_page=30") or []):
                META[f["full_name"]] = f; found.setdefault(f["full_name"], "fork:" + r)
            for l in readme_links(r):
                found.setdefault(l, "readme:" + r)
    # Write in a stable, readable form: one entry per line, newest push first.
    entries = sorted(disc.values(), key=lambda e: e["pushed_at"], reverse=True)
    (DATA / "discovered.json").write_text("[\n" + ",\n".join(json.dumps(e, ensure_ascii=False) for e in entries) + "\n]\n", encoding="utf-8")
    save(DATA / "rejected.json", rej, indent=None)
    rel = sum(1 for e in entries if e.get("release_zips"))
    print(f"discovered {len(entries)} (new this run {new_found}), rejected {len(rej)}, repos with release zip assets {rel}")


if __name__ == "__main__":
    main()
