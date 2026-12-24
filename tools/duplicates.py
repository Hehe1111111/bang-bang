"""No hero may list a skin twice. curate.py and fixes.py run this and fail on any finding.

Usage: duplicates.py [built catalog.json.gz ...]        exit 1 when a hero has a duplicate

Within one hero it looks for: the same skin id twice; one package (URL or file) on two entries; the same game skin
installed by two entries; names that are equal or one or two letters apart; and pictures that are the same or close
(also mirrored). Real recolours and outfit variants are listed in data/duplicates_allow.json. An identical picture
is never allowed. A transform (the "Final form" packages) shows the picture of its base skin and is not compared with it.

Pictures are compared as 8x8 RGB thumbnails, cached in data/image_hashes.json. New ones need Pillow and the network.
"""
import base64, gzip, io, itertools, re, sys, unicodedata, urllib.parse, urllib.request
from collections import Counter
from concurrent.futures import ThreadPoolExecutor

from common import *

NEAR, SAME = 19.0, 2.0   # mean pixel difference (0-255). Seen: recolours 4..19, a crop of the same art 18.7
SHARE = 0.25             # part of a community package's files that must carry one skin number for it to count
HASHES, ALLOW = DATA / "image_hashes.json", DATA / "duplicates_allow.json"
OURS = re.compile(r"/Hehe1111111/bang-bang/releases/download/[^/]+/[a-z0-9]+_(\d\d)\.zip$", re.I)


def usable(url):
    return bool(re.match(r"https?://[^/]+\.[^/]+/.", url or "")) and "via.placeholder.com" not in url


def small(url):
    """The same picture at about 475 px where the host can scale it, so hashing stays cheap."""
    if "static.wikia.nocookie.net" in url:
        return re.sub(r"/scale-to-width-down/\d+", "/scale-to-width-down/475", url)
    m = re.match(r"(https://liquipedia\.net/commons/images)/(\w/\w\w)/([^/]+)$", url)
    return f"{m[1]}/thumb/{m[2]}/{m[3]}/475px-{m[3]}" if m else url


def fetch_hash(url):
    from PIL import Image
    for u in dict.fromkeys([small(url), url]):
        try:
            req = urllib.request.Request(u, headers={"User-Agent": "bang-bang-catalog/1.0"})
            with urllib.request.urlopen(req, timeout=60) as r:
                im = Image.open(io.BytesIO(r.read())).convert("RGB")
            return base64.b64encode(im.resize((8, 8), Image.LANCZOS).tobytes()).decode()
        except Exception:
            continue
    return None


def entries(hero):
    """Every entry of the hero the app can show: (kind, id, name, picture, package link)."""
    links = {d["skinInfo"]: d.get("sc") or "" for d in hero.get("defaultSkins") or []}
    out = [("skin", s["id"], s["name"], s.get("image") or "", links.get(s["id"], "")) for s in hero["skins"]]
    out += [("custom", None, c["name"], c.get("image") or "", c.get("sc") or "") for c in hero.get("customSkins") or []]
    out += [("transform", t["base"], t["name"], t.get("image") or "", t.get("sc") or "")
            for t in hero.get("transforms") or []]
    return out


def update_hashes(heroes, hashes):
    """Add the hashes of pictures not seen before. -> (hashes, urls that could not be read)"""
    todo = sorted({e[3] for h in heroes for e in entries(h) if usable(e[3]) and e[3] not in hashes})
    if not todo:
        return hashes, []
    try:
        import PIL  # noqa: F401
    except ImportError:
        sys.exit(f"duplicates: {len(todo)} new pictures to compare but Pillow is missing (pip install pillow)")
    with ThreadPoolExecutor(8) as pool:
        for url, value in zip(todo, pool.map(fetch_hash, todo)):
            if value:
                hashes[url] = value
    return hashes, [u for u in todo if u not in hashes]


def distance(a, b):
    """Difference of two pictures, taking the mirrored one into account."""
    x, y = base64.b64decode(a), base64.b64decode(b)
    flip = b"".join(y[row + i:row + i + 3] for row in range(0, 192, 24) for i in range(21, -1, -3))
    return min(sum(abs(p - q) for p, q in zip(x, other)) for other in (y, flip)) / 192


def plain(name, hero):
    s = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode().lower().replace("'", "")
    words = re.findall(r"[a-z0-9]+", s)
    own = set(re.findall(r"[a-z0-9]+", hero.lower()))
    return "".join(w for w in words if w not in own) or "".join(words)


def edits(a, b):
    row = list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        row, prev = [i], row
        for j, y in enumerate(b, 1):
            row.append(min(prev[j] + 1, row[-1] + 1, prev[j - 1] + (x != y)))
    return row[-1]


def same_name(a, b, hero):
    x, y = plain(a, hero), plain(b, hero)
    if x == y:
        return True
    if re.findall(r"\d+", x) != re.findall(r"\d+", y):   # "Outfit 1" and "Outfit 2"
        return False
    short = min(len(x), len(y))
    return short >= 5 and edits(x, y) <= (2 if short >= 8 else 1)


def game_skin(link, blob, index):
    """The game's skin number a package installs: (number, True for one built from the game files)."""
    if m := OURS.search(link):
        return int(m[1]), True
    files = (index.get(blob) or {}).get("files") or []
    found = Counter(int(m[1]) for f in files
                    if (m := re.search(r"_skin0*(\d+)(?=[_.])", f[0].rsplit("/", 1)[-1], re.I)))
    if found:
        number, count = found.most_common(1)[0]
        if count >= SHARE * len(files):
            return number, False
    return None, False


def check(heroes, packages, hashes, allow=None, index=None):
    """-> one line for every duplicate, empty when there is none."""
    allow = load(ALLOW, {}) if allow is None else allow
    index = index or {}
    allowed = {(p["hero"], frozenset((p["a"], p["b"]))) for p in allow.get("pairs", [])}
    out = []
    for h in heroes:
        hero = h["heroInfo"]["name"]
        ids = Counter(s["id"] for s in h["skins"])
        out += [f"{hero}: skin id {i} is used {n} times" for i, n in ids.items() if n > 1]
        links = Counter(d["skinInfo"] for d in h.get("defaultSkins") or [] if d.get("sc"))
        out += [f"{hero}: skin id {i} has {n} packages" for i, n in links.items() if n > 1]
        es = entries(h)
        first = min((s["id"] for s in h["skins"]), default=None)   # its package restores the default slot
        for a, b in itertools.combinations(es, 2):
            pair = f"{hero}: '{a[2]}' and '{b[2]}'"
            ok = (hero, frozenset((a[2], b[2]))) in allowed
            form = {a[0], b[0]} == {"skin", "transform"} and a[1] == b[1]
            if a[4] and b[4]:
                blobs = [packages.get(e[4], {}).get("blob") for e in (a, b)]
                if a[4] == b[4] or (blobs[0] and blobs[0] == blobs[1]):
                    out.append(f"{pair} use the same package")
                elif "skin" == a[0] == b[0] and first not in (a[1], b[1]) and not ok:
                    (x, built_x), (y, built_y) = (game_skin(e[4], v, index) for e, v in zip((a, b), blobs))
                    if x is not None and x == y and (built_x or built_y):
                        out.append(f"{pair} install the same game skin ({x:02d})")
            if same_name(a[2], b[2], hero) and not ok and not form:
                out.append(f"{pair} have the same name")
            if form or not (a[3] and b[3]):
                continue
            d = 0.0 if a[3] == b[3] else (
                distance(hashes[a[3]], hashes[b[3]]) if a[3] in hashes and b[3] in hashes else None)
            if d is not None and (d < SAME or (d < NEAR and not ok)):
                out.append(f"{pair} have {'the same' if d < SAME else 'nearly the same'} picture ({d:.1f})")
    return out


def run(heroes, packages, index=None):
    """Hash new pictures, save the cache and return the findings (also written to data/duplicates.txt)."""
    hashes = load(HASHES, {})
    before = len(hashes)
    hashes, unread = update_hashes(heroes, hashes)
    if len(hashes) != before:
        save(HASHES, dict(sorted(hashes.items())), indent=0)
    for url in unread:
        print("duplicates: picture not readable, not compared:", url)
    found = check(heroes, packages, hashes, index=index)
    report = DATA / "duplicates.txt"
    if found:
        report.write_text("\n".join(found) + "\n", encoding="utf-8")
        print("\n".join(["Duplicate skins (fix data/fixes.json, or allow a real recolour in "
                         "data/duplicates_allow.json):", *found]))
    elif report.exists():
        report.unlink()
    return found


def main():
    index_file = DATA / "packages.json.gz"
    index = json.loads(gzip.decompress(index_file.read_bytes())) if index_file.exists() else {}
    names = sys.argv[1:] or [str(ROOT / "dist" / n) for n in ("catalog.json.gz", "catalog-v2.json.gz")]
    found = []
    for name in names:
        cat = json.loads(gzip.decompress(Path(name).read_bytes()))
        found += run(cat["heroes"], cat["packages"], index)
    print(len(set(found)), "duplicates")
    sys.exit(1 if found else 0)


if __name__ == "__main__":
    main()
