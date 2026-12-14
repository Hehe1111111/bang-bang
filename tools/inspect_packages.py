"""Read zip directories over HTTP range requests (about 16 KB each) instead of downloading archives.

Usage: inspect_packages.py refs | candidates | all   (all = every unique zip over 2 KB in sources.json)
Results are keyed by git blob sha in data/packages.json.gz, so unchanged files are never re-read.
"""
import gzip, struct, sys, threading
from concurrent.futures import ThreadPoolExecutor
from common import *

INDEX = DATA / "packages.json.gz"

def load_index():
    return json.loads(gzip.decompress(INDEX.read_bytes())) if INDEX.exists() else {}

def save_index(idx):
    INDEX.write_bytes(gzip.compress(json.dumps(idx, ensure_ascii=False, sort_keys=True).encode(), 9, mtime=0))

def fetch(url, start, end):
    for attempt in range(4):
        try:
            req = urllib.request.Request(url, headers={"Range": f"bytes={start}-{end}", "User-Agent": "library-tools",
                                                       "Accept-Encoding": "identity"})
            with urllib.request.urlopen(req, timeout=60) as r:
                if r.status != 206:
                    raise ValueError(f"HTTP {r.status}, range ignored")
                return r.read()
        except urllib.error.HTTPError as e:
            if e.code == 404:
                raise
            if attempt == 3:
                raise
            time.sleep(30 if e.code == 429 else 2 * (attempt + 1))
        except (urllib.error.URLError, TimeoutError, ConnectionError):
            if attempt == 3:
                raise
            time.sleep(2 * (attempt + 1))

def directory(url, size):
    tail_at = max(0, size - 16384)
    tail = fetch(url, tail_at, size - 1)
    e = tail.rfind(b"PK\5\6")
    if e < 0 and tail_at:
        tail_at = max(0, size - 66000); tail = fetch(url, tail_at, size - 1); e = tail.rfind(b"PK\5\6")
    if e < 0:
        return {"error": "not a zip"}
    count, cd_size, cd_off = struct.unpack("<HII", tail[e + 10:e + 20])
    # Some archives carry a prefix, so trust the position of the end record.
    cd_at = tail_at + e - cd_size
    cd = tail[cd_at - tail_at:e] if cd_at >= tail_at else fetch(url, cd_at, cd_at + cd_size - 1)
    files, newest, pos, flags = [], "", 0, set()
    while pos + 46 <= len(cd) and cd[pos:pos + 4] == b"PK\1\2":
        gp, method, t, d, crc, csz, usz, n, x, c = struct.unpack("<HHHHIIIHHH", cd[pos + 8:pos + 34])
        raw = cd[pos + 46:pos + 46 + n]
        name = raw.decode("utf-8" if gp & 0x800 else "cp437", "replace").replace("\\", "/")
        pos += 46 + n + x + c
        if gp & 1:
            flags.add("encrypted")
        if name.endswith("/"):
            continue
        if name.startswith("/") or ".." in name.split("/"):
            flags.add("unsafe-path")
        files.append([name, usz, f"{crc:08x}"])
        newest = max(newest, f"{1980 + (d >> 9)}-{(d >> 5) & 15:02d}")
    out = {"size": size, "built": newest, "files": files}
    if len(files) == 0 or pos != len(cd):
        flags.add("truncated")
    if flags:
        out["flags"] = sorted(flags)
    return out

def run(jobs):
    idx, lock, done = load_index(), threading.Lock(), [0]
    todo = {sha: (r, p, size) for r, p, size, sha in jobs if sha not in idx and size > 22}
    def one(item):
        sha, (repo, path, size) = item
        try:
            res = directory(raw_url(repo, path), size)
        except Exception as ex:
            # 429/5xx are temporary: store nothing so the next run tries again.
            res = {"error": f"HTTP {ex.code}"} if isinstance(ex, urllib.error.HTTPError) and ex.code in (403, 404, 410, 451) else None
        with lock:
            if res:
                idx[sha] = res
            done[0] += 1
            if done[0] % 500 == 0:
                save_index(idx); print(done[0], "/", len(todo), flush=True)
    with ThreadPoolExecutor(16) as ex:
        list(ex.map(one, todo.items()))
    save_index(idx)
    print(f"{len(todo)} requested, {sum('error' in v for v in idx.values())} unreadable, {len(idx)} indexed")

NOT_SKINS = re.compile(r"emote|recall|(?<![a-z])maps?(?![a-z])|trail|effect|elimination|respawn|music|intro|loading|wallpaper|analog|drone", re.I)

def every_zip():
    """One job per unique git blob: every .zip over 2 KB in the source index."""
    seen = {}
    for repo, s in sorted(load(DATA / "sources.json").items(), key=lambda kv: kv[1].get("pushed_at", ""), reverse=True):
        if NOT_SKINS.search(repo.split("/")[1]):
            continue
        for path, (size, sha) in s["files"].items():
            if path.lower().endswith(".zip") and size > 2000 and sha not in seen and not NOT_SKINS.search(path):
                seen[sha] = (repo, path, size, sha)   # newest-pushed repo first
    return list(seen.values())

def referenced():
    src = load(DATA / "sources.json"); low = {r.lower(): r for r in src}
    for _, _, e in entries():
        p = parse(e["sc"]); r = p and low.get(p[0].lower())
        f = r and src[r]["files"].get(p[1])
        if f:
            yield r, p[1], f[0], f[1]

if __name__ == "__main__":
    if sys.argv[1] == "refs":
        run(referenced())
    elif sys.argv[1] == "all":
        run(every_zip())
    else:
        run([tuple(j) for j in load(DATA / "candidates.json")])
