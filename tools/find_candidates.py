"""Match unreferenced zips to catalog skins by hero + full skin name (or a dead link's file name)."""
import unicodedata
from collections import defaultdict
from common import *

JUNK = {"the", "of", "and", "skin", "s", "a"}
ALIASES = {"yisunshin": ["yi sun shin", "yss"], "popolandkupa": ["popol"], "change": ["chang e"],
           "xborg": ["x borg"], "yuzhong": ["yu zhong"], "luoyi": ["luo yi"], "lapulapu": ["lapu lapu", "lapu"]}

def words(s):
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode().lower().replace("'", "")
    return re.sub(r"[^a-z0-9]+", " ", s).split()

def tier(s):
    """'Starlight Skin' -> 'starlight'; None for tiers that do not identify one skin."""
    t = " ".join(w for w in words(re.sub(r"\(.*?\)", "", s)) if w != "skin")
    return None if t in ("", "default", "basic", "updated", "normal", "limited") else t

# Uploaders call the original skin "normal skin", "basic skin" etc.; links already in use follow this pattern.
BASIC_NAMES = ["normal skin", "normal", "basic skin", "basic", "default skin", "default", "skin biasa", "original"]

def kind(s):
    return " ".join(w for w in words(re.sub(r"\(.*?\)", "", s)) if w != "skin")

def main():
    src = load(DATA / "sources.json"); heroes = load(CATALOG / "heroes.json")
    low = {r.lower(): r for r in src}
    used, by_base = set(), defaultdict(list)
    for _, _, e in entries():
        if (p := parse(e["sc"])):
            used.add((p[0].lower(), p[1]))
    pool = []
    for r, s in src.items():
        for path, (size, sha) in s["files"].items():
            if not path.lower().endswith(".zip") or size < 2000:
                continue
            flat = (r + "/" + path).lower().replace("_", "-").replace(" ", "-")
            base = path.rsplit("/", 1)[-1][:-4]
            by_base[" ".join(words(base))].append((r, path, size, sha))
            if "skin-to-skin" in flat or "skintoskin" in flat or "backup" in flat or "to" in words(base) or (r.lower(), path) in used:
                continue
            w = words(base)
            # Folder names often carry the hero ("alucard/lone-hero.zip").
            ctx = w + words(path.rsplit("/", 2)[-2] if "/" in path else "")
            pool.append((" " + " ".join(ctx) + " ", "".join(w), set(ctx), (r, path, size, sha)))
    by_exact = {}
    for x in pool:
        name = re.sub(r"\bstar\b", "starlight", " ".join(words(x[3][1].rsplit("/", 1)[-1][:-4])))
        by_exact.setdefault(name, []).append(x[3])
    out, matched, by_tier = [], {}, {}
    for h in heroes:
        hero = h["heroInfo"]["name"]; hw = words(hero); key = "".join(hw)
        forms = [" ".join(hw)] + ALIASES.get(key, [])
        mine = [x for x in pool if any(f" {f} " in x[0] for f in forms) or x[1].startswith(key)]
        link = {d["skinInfo"]: d["sc"] for d in h.get("defaultSkins") or [] if d.get("sc")}
        names = [set(words(s["name"])) - JUNK - set(hw) for s in h["skins"]]
        tiers = [tier(s.get("type", "")) for s in h["skins"]]
        kinds = [kind(s.get("type", "")) for s in h["skins"]]
        for s, need, t in zip(h["skins"], names, tiers):
            # "aamon collector.zip" is unambiguous when the hero has one collector skin.
            if t and tiers.count(t) == 1:
                hits = [x for f in {" ".join(hw), *ALIASES.get(key, [])} for x in by_exact.get(f"{f} {t}", [])]
                if hits:
                    by_tier[f"{h['heroInfo']['id']}:{s['id']}"] = hits; out += hits
            if kinds[h["skins"].index(s)] in ("basic", "default") and sum(k in ("basic", "default") for k in kinds) == 1:
                hits = [x for f in {" ".join(hw), *ALIASES.get(key, [])} for b in BASIC_NAMES for x in by_exact.get(f"{f} {b}", [])]
                if hits:
                    by_tier[f"{h['heroInfo']['id']}:{s['id']}"] = hits; out += hits
            if not need:
                continue
            # A longer sibling name that also matches wins ("Lightborn" vs "Lightborn Striker").
            rivals = [n for n in names if need < n]
            hits = [x[3] for x in mine if need <= x[2] and not any(r <= x[2] for r in rivals)]
            sc = link.get(s["id"]); p = sc and parse(sc)
            alive = p and src.get(low.get(p[0].lower()), {}).get("files", {}).get(p[1])
            if not alive and p:
                b = " ".join(words(p[1].rsplit("/", 1)[-1].rsplit(".", 1)[0]))
                hits += [x for x in by_base[b] if x not in hits]
            if hits:
                matched[f"{h['heroInfo']['id']}:{s['id']}"] = hits; out += hits
    save(DATA / "candidates.json", sorted(set(map(tuple, out))), indent=None)
    save(DATA / "matches.json", matched, indent=None)
    save(DATA / "matches_tier.json", by_tier, indent=None)
    print(f"{len(by_tier)} skins have a tier-named alternative; {len(matched)} skins have {len(set(x[3] for x in out))} alternative packages")

if __name__ == "__main__":
    main()
