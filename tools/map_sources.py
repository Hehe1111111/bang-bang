"""Index every file (size + git blob sha) in the known source repos, without cloning them."""
import sys
from concurrent.futures import ThreadPoolExecutor
from common import *

def index(repo):
    meta = api(f"repos/{repo}")
    if not meta:
        return repo, {"alive": False, "files": {}}
    tree = api(f"repos/{repo}/git/trees/{urllib.parse.quote(meta['default_branch'], safe='')}?recursive=1") or {}
    files = {t["path"]: [t["size"], t["sha"]] for t in tree.get("tree", [])
             if t["type"] == "blob" and t["path"].lower().endswith((".zip", ".unity3d"))}
    return repo, {"alive": True, "pushed_at": meta["pushed_at"], "branch": meta["default_branch"],
                  "size_kb": meta["size"], "truncated": tree.get("truncated", False),
                  "commit": tree.get("sha"), "files": files}

def main():
    repos = {p[0] for _, _, e in entries() if (p := parse(e["sc"]))}
    owners = {r.split("/")[0] for r in repos}
    for o in sorted(owners):
        for page in range(1, 6):
            got = api(f"users/{o}/repos?per_page=100&page={page}") or []
            repos |= {r["full_name"] for r in got if not r["fork"]}
            if len(got) < 100:
                break
    repos |= {r["repo"] for r in load(DATA / "discovered.json", [])} | set(sys.argv[1:])
    with ThreadPoolExecutor(8) as ex:
        src = dict(ex.map(index, sorted(repos)))
    save(DATA / "sources.json", src, indent=None)
    live = [s for s in src.values() if s["alive"]]
    zips = sum(p.lower().endswith(".zip") for s in live for p in s["files"])
    print(f"{len(src)} repos, {len(live)} alive, {zips} zips, truncated {sum(s['truncated'] for s in live)}")

if __name__ == "__main__":
    main()
