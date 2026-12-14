"""Compare live sources with the last index: deleted repos, broken links, changed files, new packages.

Writes data/monitor.md. The catalog stays pinned to known file hashes, so a change at a source is
reported but never adopted by itself.
"""
import datetime, os
from common import *
import map_sources

def main():
    old = load(DATA / "sources.json"); sel = load(DATA / "selection.json")
    try:
        map_sources.main()
    except Exception as e:   # a flaky API must not stop the run: keep the old index and say so
        print("source scan failed, keeping the old index:", str(e)[:120])
        scan_error = str(e)[:200]
    else:
        scan_error = ""
    new = load(DATA / "sources.json")
    dead = sorted(r for r, s in old.items() if s["alive"] and not new.get(r, {}).get("alive"))
    back = sorted(r for r, s in old.items() if not s["alive"] and new.get(r, {}).get("alive"))
    fresh = sorted(set(new) - set(old))
    from collections import Counter
    copies = Counter(f[1] for r_ in new.values() if r_.get("alive") for f in r_["files"].values())
    broken, changed = [], []
    for blob, s in sel.items():
        if s.get("alt"):
            continue
        repo, path = parse(s["url"]); now = new.get(repo, {}); f = now.get("files", {}).get(path)
        safe = "same file exists elsewhere" if copies[blob] else "no other copy"
        if not f: broken.append((repo, path, safe))
        elif f[1] != blob: changed.append((repo, path, safe))
    known = {f[1] for s in old.values() for f in s["files"].values()}
    added = sorted(((s["pushed_at"][:10], r, p) for r, s in new.items() for p, f in s["files"].items()
                    if f[1] not in known), reverse=True)
    def block(title, rows): return [f"## {title} ({len(rows)})", ""] + [f"- {x}" for x in rows[:100]] + ([f"- … and {len(rows) - 100} more"] if len(rows) > 100 else []) + [""]
    L = [f"# Source check {datetime.date.today()}", ""]
    L += block("Deleted repositories", dead) + block("Restored repositories", back) + block("New repositories", fresh)
    L += block("Broken links in use", [f"`{r}/{p}` ({s})" for r, p, s in broken])
    L += block("Changed at the source", [f"`{r}/{p}` ({s})" for r, p, s in changed])
    L += block("New packages", [f"{d} `{r}/{p}`" for d, r, p in added])
    if scan_error:
        L += ["## Source scan problem", "", f"The scan failed and the old index was kept: `{scan_error}`", ""]
    L += ["To adopt new or changed files, run the **Update catalog** workflow."]
    (DATA / "monitor.md").write_text("\n".join(L) + "\n", encoding="utf-8")
    alert = bool(dead or broken or changed or fresh or added)
    if os.environ.get("GITHUB_OUTPUT"):
        with open(os.environ["GITHUB_OUTPUT"], "a") as o: o.write(f"alert={str(alert).lower()}\n")
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as o: o.write("\n".join(L[:60]) + "\n")
    print(f"dead {len(dead)}, broken {len(broken)}, changed {len(changed)}, new packages {len(added)}, new repos {len(fresh)}")

if __name__ == "__main__":
    main()
