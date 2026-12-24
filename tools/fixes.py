"""Hand corrections that every catalog build must keep, from data/fixes.json.

Usage: fixes.py [built catalog.json.gz ...]
Applies them to data/catalog/heroes.json and to the given built catalogs (in place), then runs duplicates.py on them.
curate.py applies them on every build; skins.py does not add a removed or renamed skin back.

remove: {hero, id, name, keep, reason}   rename: {hero, id, was, name}
image:  {hero, id, url}                  hero:   {name: {info: {...heroInfo}, skill: {...}}}
unlink: {hero, id, file, reason}         a package that installs another skin: never link this file to this skin again
"""
import datetime, gzip, sys, urllib.parse
from common import *


def fixes():
    return load(DATA / "fixes.json", {})


def file_of(url):
    return urllib.parse.unquote((url or "").rsplit("/", 1)[-1])


def unlinked(hero, fix=None):
    """(skin id, package file name) pairs that must not be linked."""
    fix = fixes() if fix is None else fix
    return {(x["id"], x["file"]) for x in fix.get("unlink", []) if x["hero"] == hero}


def apply(heroes, fix=None):
    """Change the hero entries in place. Running it twice changes nothing more."""
    fix = fixes() if fix is None else fix
    for h in heroes:
        name = h["heroInfo"]["name"]
        mine = lambda kind: [x for x in fix.get(kind, []) if x["hero"] == name]
        gone = {(x["id"], x["name"]) for x in mine("remove")}
        ids = {s["id"] for s in h["skins"] if (s["id"], s["name"]) in gone}
        h["skins"] = [s for s in h["skins"] if s["id"] not in ids]
        cut = unlinked(name, fix)
        h["defaultSkins"] = [d for d in h.get("defaultSkins") or []
                             if d["skinInfo"] not in ids and (d["skinInfo"], file_of(d.get("sc"))) not in cut]
        h["skinToSkin"] = [g for g in h.get("skinToSkin") or [] if not any(s["skinInfo"] in ids for s in g)]
        skins = {s["id"]: s for s in h["skins"]}
        for x in mine("rename"):
            if x["id"] in skins and skins[x["id"]]["name"] == x["was"]:
                skins[x["id"]]["name"] = x["name"]
        for x in mine("image"):
            if x["id"] in skins:
                skins[x["id"]]["image"] = x["url"]
        extra = fix.get("hero", {}).get(name, {})
        h["heroInfo"].update(extra.get("info", {}))
        if extra.get("skill"):
            h["skill"] = extra["skill"]
    return heroes


def dropped_names(hero, fix=None):
    """Names the hero's skins had before the corrections, which must not come back as new skins."""
    fix = fixes() if fix is None else fix
    return [x["name"] for x in fix.get("remove", []) if x["hero"] == hero] + \
           [x["was"] for x in fix.get("rename", []) if x["hero"] == hero]


def patch_catalog(path, fix):
    """Apply the corrections to a built catalog and forget the packages only removed skins used."""
    cat = json.loads(gzip.decompress(path.read_bytes()))
    before = json.dumps(cat, sort_keys=True)

    def links():
        out = {c.get("sc") for l in cat["lists"].values() for c in l}
        for h in cat["heroes"]:
            out |= {d.get("sc") for d in h.get("defaultSkins") or []}
            out |= {s.get("sc") for g in h.get("skinToSkin") or [] for s in g}
            out |= {c.get("sc") for k in ("customSkins", "transforms") for c in h.get(k) or []}
        return out

    used = links()
    from curate import clean_images      # curate imports this module
    apply(cat["heroes"], fix)
    clean_images(cat["heroes"])
    art = load(DATA / "artwork.json", {})
    for h in cat["heroes"]:
        info = h["heroInfo"]
        if not info.get("art") and art.get(info["name"]):
            info.update(art=art[info["name"]], artFocus=0.5)
    for url in used - links():
        cat["packages"].pop(url, None)
    if json.dumps(cat, sort_keys=True) == before:
        return False
    cat["generated"] = datetime.datetime.now(datetime.timezone.utc).replace(microsecond=0).isoformat()
    path.write_bytes(gzip.compress(json.dumps(cat, ensure_ascii=False, separators=(",", ":")).encode(), 9, mtime=0))
    return True


def main():
    fix = fixes()
    file = CATALOG / "heroes.json"
    original = file.read_bytes()
    text = json.dumps(apply(json.loads(original), fix), ensure_ascii=False, indent=2) + "\n"
    if b"\r\n" in original:
        text = text.replace("\n", "\r\n")
    if text.encode() != original:
        file.write_bytes(text.encode())
        print("heroes.json updated")
    for name in sys.argv[1:]:
        print(name, "updated" if patch_catalog(Path(name), fix) else "unchanged")
    if sys.argv[1:]:
        import duplicates
        duplicates.main()


if __name__ == "__main__":
    main()
