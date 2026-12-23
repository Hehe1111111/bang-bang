"""Add new skins, current hero art, and better pictures from the skin galleries of the Mobile Legends wiki.

Usage: skins.py [--dry]
Each hero page on mobile-legends.fandom.com lists its skins under "Splash art" and "Painted skins".
Skins the catalog lacks are appended without a package; curate.py gives them one when it turns up.
Pictures that are dead or hosted in somebody's GitHub repo are replaced by the wiki's copy.
Nothing is removed or renamed, and what data/fixes.json removed or renamed is not added again. If the wiki cannot be read, the catalog stays as it is.
"""
import difflib, sys, unicodedata
from common import *
from fixes import dropped_names, fixes

WIKI = "https://mobile-legends.fandom.com/api.php?format=json&"
SECTION = re.compile(r"^=+\s*(.+?)\s*=+\s*$", re.M)
FILE = re.compile(r"^(?:File:|Image:)?([^|\n]+?\.(?:jpe?g|png|webp))\s*\|\s*(.*)$", re.M | re.I)
WANTED = {"splash art": "New Skin", "splash arts": "New Skin", "artwork": "New Skin", "painted skins": "Painted Skin"}
MAX_NEW = 150      # more than this in one run means the page layout changed, not that new skins came out


def get(query):
    for attempt in range(3):
        try:
            req = urllib.request.Request(WIKI + query, headers={"User-Agent": "library-tools/1.0"})
            with urllib.request.urlopen(req, timeout=60) as r:
                return json.load(r)
        except (urllib.error.URLError, TimeoutError, ValueError):
            if attempt == 2:
                raise
            time.sleep(5)


def batches(items, n=50):
    return [items[i:i + n] for i in range(0, len(items), n)]


def pages(names):
    """-> {hero name: wikitext}"""
    out = {}
    for part in batches(names):
        q = get("action=query&prop=revisions&rvprop=content&rvslots=main&redirects=1&titles="
                + urllib.parse.quote("|".join(part)))["query"]
        back = {r["to"]: r["from"] for k in ("normalized", "redirects") for r in q.get(k, [])}
        for p in q["pages"].values():
            if "revisions" in p:
                t = p["title"]
                while t not in part and t in back:
                    t = back[t]
                out[t] = p["revisions"][0]["slots"]["main"]["*"]
    return out


def gallery(text):
    """-> [(skin name, file name, type)]"""
    marks = list(SECTION.finditer(text)); out = []
    for i, m in enumerate(marks):
        kind = WANTED.get(m.group(1).lower())
        if not kind:
            continue
        body = text[m.end():marks[i + 1].start() if i + 1 < len(marks) else len(text)]
        for f, caption in FILE.findall(body):
            name = re.sub(r"<[^>]+>|'{2,}|\{\{.*?\}\}", " ", caption)
            name = re.sub(r"\[\[(?:[^|\]]*\|)?([^\]]*)\]\]", r"\1", name)
            name = " ".join(name.split())
            if 2 <= len(name) <= 60:
                out.append((name, f.strip(), kind))
    return out


def flat(s, hero=""):
    f = lambda x: re.sub(r"[^a-z0-9]", "", unicodedata.normalize("NFKD", x).encode("ascii", "ignore").decode().lower())
    s, h = f(s), f(hero)
    return s.replace(h, "") or s if h else s


def similar(a, b):
    """How alike two flattened names are, 0..1. One name inside the other counts as alike."""
    if a == b:
        return 1.0
    short, long = sorted((a, b), key=len)
    if len(short) >= 5 and short in long:
        return 0.9
    return difflib.SequenceMatcher(None, a, b).ratio()


def pair(hero, skins, found):
    """Match wiki skins to catalog skins one to one, best first. -> ({skin index: found index}, unmatched found)"""
    scores = sorted(((similar(flat(s["name"], hero), flat(f[0], hero)), i, j)
                     for i, s in enumerate(skins) for j, f in enumerate(found)), reverse=True)
    hit, used = {}, set()
    for v, i, j in scores:
        if v >= 0.75 and i not in hit and j not in used:
            hit[i] = j; used.add(j)
    # A leftover that still looks like some skin is a spelling variant or a duplicate, not a new skin.
    rest = [j for j in range(len(found)) if j not in used
            and max((similar(flat(s["name"], hero), flat(found[j][0], hero)) for s in skins), default=0) < 0.75]
    return hit, rest


def weak(url):
    u = url or ""
    return not u.startswith("http") or "via.placeholder.com" in u or "github" in u.split("/")[2]


def image_urls(files, width=1000):
    out = {}
    for part in batches(sorted(files)):
        q = get("action=query&prop=imageinfo&iiprop=url&titles=" + urllib.parse.quote("|".join("File:" + f for f in part)))["query"]
        back = {}
        for r in q.get("normalized", []):
            back.setdefault(r["to"], []).append(r["from"])
        for p in q["pages"].values():
            if p.get("imageinfo"):
                url = p["imageinfo"][0]["url"].split("/revision/")[0] + f"/revision/latest/scale-to-width-down/{width}"
                for t in [p["title"], *back.get(p["title"], [])]:
                    out[t.split(":", 1)[1]] = url
    return out


def plan(heroes, texts):
    """-> (new skins [(hero, name, file, type)], pictures [(hero, skin, file)])"""
    new, pics = [], []
    fix = fixes()
    for h in heroes:
        name = h["heroInfo"]["name"]; found = gallery(texts.get(name, ""))
        gone = {flat(n, name) for n in dropped_names(name, fix)} - {flat(s["name"], name) for s in h["skins"]}
        found = [f for f in found if flat(f[0], name) not in gone]
        hit, rest = pair(name, h["skins"], found)
        pics += [(h, h["skins"][i], found[j][1]) for i, j in hit.items() if weak(h["skins"][i].get("image"))]
        seen = set()
        for j in rest:
            if flat(found[j][0]) not in seen:
                seen.add(flat(found[j][0])); new.append((h, *found[j]))
    return new, pics


def hero_art(texts):
    """{hero: url} of the default skin's splash art. The official API still serves art from before the revamps."""
    first = {n: next((g[1] for g in gallery(t) if g[2] == "New Skin"), None) for n, t in texts.items()}
    urls = image_urls({f for f in first.values() if f}, 1600)
    return {n: urls[f] for n, f in first.items() if f in urls}


def main():
    heroes = load(CATALOG / "heroes.json")
    try:
        texts = pages([h["heroInfo"]["name"] for h in heroes])
        new, pics = plan(heroes, texts)
        if len(new) > MAX_NEW:
            print(f"{len(new)} new skins at once looks wrong, nothing changed"); return
        urls = image_urls({n[2] for n in new} | {p[2] for p in pics})
        art = hero_art(texts)
    except Exception as e:
        print("wiki not readable, catalog unchanged:", str(e)[:120]); return
    if "--dry" in sys.argv:
        for h, n, f, t in new: print("new", h["heroInfo"]["name"], "|", n, "|", t, "|", f in urls)
    for h, n, f, t in new:
        nid = max((s["id"] for s in h["skins"]), default=0) + 1
        first = not h["skins"] and t == "New Skin"
        h["skins"].append({"name": n, "image": urls.get(f, ""), "type": "Default Skin" if first else t, "id": nid})
    fixed = 0
    for h, s, f in pics:
        if f in urls: s["image"] = urls[f]; fixed += 1
    left = sum(weak(s.get("image")) for h in heroes for s in h["skins"])
    if "--dry" not in sys.argv:
        save(DATA / "artwork.json", {**load(DATA / "artwork.json", {}), **art})
    if "--dry" not in sys.argv and (new or fixed):
        (CATALOG / "heroes.json").write_text(json.dumps(heroes, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"wiki: {len(texts)} heroes read, {len(new)} skins added, {fixed} pictures replaced, {left} still weak, {len(art)} hero art")


if __name__ == "__main__":
    main()
