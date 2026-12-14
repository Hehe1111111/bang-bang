"""Check every package URL in dist/catalog.json.gz (and its alt URLs) with an unauthenticated HEAD request.

A URL is good when it answers 200 with the size the catalog states. Failures are written to
data/dead_urls.json as "repo/path"; curate.py then ignores those files and picks another source (the same
file in another repo, or another candidate). Usage: verify_urls.py   (exit 0 always; prints counts)
Temporary errors (429, 5xx, timeouts) are retried and, if they persist, not counted as dead.
"""
import gzip, threading
from concurrent.futures import ThreadPoolExecutor
from common import *


def head(url, size):
    """-> 'ok' | 'dead' | 'unknown'"""
    for attempt in range(4):
        req = urllib.request.Request(url, method="HEAD", headers={"User-Agent": "library-tools", "Accept-Encoding": "identity"})
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                length = r.headers.get("Content-Length")
                return "ok" if r.status == 200 and (length is None or int(length) == size) else "dead"
        except urllib.error.HTTPError as e:
            if e.code in (404, 410, 451, 403):
                return "dead"
            time.sleep(20 if e.code == 429 else 3 * (attempt + 1))
        except (urllib.error.URLError, TimeoutError, ConnectionError):
            time.sleep(3 * (attempt + 1))
    return "unknown"


def main():
    cat = json.loads(gzip.decompress((ROOT / "dist" / "catalog.json.gz").read_bytes()))
    jobs = {}
    for url, p in cat["packages"].items():
        jobs[url] = p["size"]
        for a in p.get("alt", []):
            jobs[a] = p["size"]
    result, lock = {}, threading.Lock()

    def one(item):
        r = head(*item)
        with lock:
            result[item[0]] = r
    with ThreadPoolExecutor(16) as ex:
        list(ex.map(one, jobs.items()))
    dead = {}
    for url, r in result.items():
        if r == "dead" and (pp := parse(url)):
            dead[f"{pp[0]}/{pp[1]}"] = "HEAD failed or wrong size"
    save(DATA / "dead_urls.json", dead, indent=None)
    primary_ok = sum(result[u] == "ok" for u in cat["packages"])
    print(f"checked {len(result)} URLs: {sum(r == 'ok' for r in result.values())} ok, {len(dead)} dead, "
          f"{sum(r == 'unknown' for r in result.values())} unknown; primaries ok {primary_ok}/{len(cat['packages'])}; "
          f"{sum(bool(p.get('alt')) for p in cat['packages'].values())} packages have an alt")


if __name__ == "__main__":
    main()
