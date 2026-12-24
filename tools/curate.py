"""Score packages, choose the best one per skin and build dist/catalog.json.gz + REPORT.md.

Scores are static evidence (archive contents and dates), not in-game tests.
"""
import datetime, gzip, sys
from collections import Counter, defaultdict
from common import *
import duplicates
import fixes
from inspect_packages import load_index
from find_candidates import words, JUNK

SWITCH_MARGIN = 12      # an alternative must be clearly better before it replaces a working link
ROOTS = {"art", "ui", "audio", "astcinpack", "document", "scenes", "assets"}
THIS_MONTH = datetime.date.today().strftime("%Y-%m")
HERO = re.compile(r"(?:^|/)(?:zzp\d_)?hero_(?:next|lod_)?([a-z0-9]+?)_skin", re.I)
SLOT = re.compile(r"/hero_[a-z0-9]+_skin(\d*)(?:_high|_\d)?(?:_add)?\.unity3d$", re.I)

SHARED = re.compile(r"/(shadervariants\w*|inbattledepend\w*|herotexturedepend\w*)\.unity3d$", re.I)   # used by every hero

def parts(pkg):
    """{part name: (size, skin number)} for the models and effects in a package.
    Interface pictures and voice lines are left out: copies of one skin differ there without any visible effect."""
    out = {}
    for f in pkg.get("files", []):
        n = f[0].lower(); b = n.rsplit("/", 1)[-1]
        if n.startswith("art/") and b.endswith(".unity3d") and "heroshow" not in b and not SHARED.search("/" + b) and f[1] > 1500:
            m = re.search(r"_skin(\d+)", b)
            out[b] = (f[1], m.group(1) if m else "")
    return out

def fuller(new, old):
    """How many more parts `new` has than `old`, or 0 when they are not the same skin or `new` also lacks some.
    Repacked copies get new checksums but keep the size to within a few bytes, so a part is the same by name and size."""
    if len(old) < 4:
        return 0
    same = sum(k in new and abs(new[k][0] - v[0]) <= 64 for k, v in old.items())
    lost = sum(k not in new for k in old)
    # zzp files are the extra effect layers and keep the number of the original skin, so one number means one skin.
    # Any other numbered file replaces a different skin of the hero, which is not what this package is for.
    extra = [k for k in new if k not in old and (k.startswith("zzp") or not new[k][1])]
    numbers = {new[k][1] for k in new if k.startswith("zzp")} - {""}
    heroes_in = lambda p: {m.group(1) for k in p if (m := HERO.search(k))}
    if heroes_in(new) - heroes_in(old):   # carries another hero's model too
        return 0
    others = lambda p: sum(bool(v[1]) and not k.startswith("zzp") for k, v in p.items())
    model = [k for k in old if re.match(r"hero_\w+_skin(_high_add|_extlow_add)?\.unity3d$", k)]
    if not model or any(k not in new or abs(new[k][0] - old[k][0]) > 64 for k in model):   # must be the same hero model
        return 0
    if (same < 0.7 * len(old) or lost > 0.1 * len(old) or len(extra) <= lost or len(numbers) > 1
            or others(new) > others(old)):
        return 0
    return len(extra) - lost

def overlap(p, q):
    """Share of the parts in q that p holds too (same name and size)."""
    return sum(k in p and abs(p[k][0] - v[0]) <= 64 for k, v in q.items()) / max(1, len(q))

def facts(pkg):
    names = [f[0].lower() for f in pkg.get("files", [])]
    fx = sum(bool(re.search(r"_(skill|attack|ulti|cityaction|zhaohuan|ren)", n)) for n in names)
    return {
        "codes": Counter(m.group(1).lower() for n in names if (m := HERO.search(n))),
        "slots": {m.group(1) for n in names if (m := SLOT.search(n))},
        "model": any(HERO.search(n) and "_skin" in n for n in names),
        "fx": fx,
        "ui": any(n.startswith(("ui/", "astcinpack/ui/")) for n in names),
        "audio": any(n.endswith(".bnk") for n in names),
        "tiers": sum(any(f"zzp{i}_" in n for n in names) for i in (1, 2)),
        "manifest": any(n.startswith("document/") for n in names),
        "shared": any(SHARED.search(n) for n in names),
        "odd_root": sorted({n.split("/")[0] for n in names} - ROOTS),
        "wrapped": bool(names) and sum(n.startswith(("art/", "ui/", "audio/", "astcinpack/", "document/")) for n in names) < len(names) / 2,
    }

THUMB = re.compile(r"^(https://liquipedia\.net/[a-z]+/commons/images|https://liquipedia\.net/commons/images)/thumb/(.+?)/\d+px-[^/]+$")

def clean_url(v):
    """Liquipedia thumbnail -> original file; dead via.placeholder.com images -> ''."""
    if "via.placeholder.com" in v:
        return ""
    m = THUMB.match(v)
    return f"{m.group(1)}/{m.group(2)}" if m else v

def clean_images(o):
    if isinstance(o, dict):
        for k, v in o.items():
            o[k] = clean_url(v) if isinstance(v, str) and v.startswith("http") and k != "sc" else clean_images(v)
    elif isinstance(o, list):
        for i, v in enumerate(o):
            o[i] = clean_url(v) if isinstance(v, str) and v.startswith("http") else clean_images(v)
    return o

def previous_packages(catalog_name):
    """(repo lower, path) -> (pinned url, package record) from the catalog published last time."""
    f = ROOT / "dist" / catalog_name
    if not f.exists():
        f = ROOT / "dist" / "catalog.json.gz"
    out = {}
    if f.exists():
        for url, rec in json.loads(gzip.decompress(f.read_bytes())).get("packages", {}).items():
            if (p := parse(url)):
                out[(p[0].lower(), p[1])] = (url, rec)
    return out

def valid_date(built):
    return built if "2016-01" < built <= THIS_MONTH and re.search(r"-(0[1-9]|1[0-2])$", built) else ""

def judge(pkg, kind, hero_codes=None, foreign=frozenset(), hint=""):
    """-> (score, health, notes); score 0 means rejected."""
    if not pkg or "error" in pkg or not pkg.get("files"):
        return 0, "missing", [pkg["error"] if pkg and "error" in pkg else "not found"]
    bad = set(pkg.get("flags", [])) & {"unsafe-path", "encrypted", "truncated"}
    if bad:
        return 0, "missing", sorted(bad)
    f, notes, hero_kind = facts(pkg), [], kind in ("skin", "s2s")
    if f["wrapped"]:
        return 0, "missing", ["files are not under the game's asset folders"]
    # Model names often differ from hero names, so only a model known to belong to another hero is wrong.
    if hero_kind and hero_codes and set(f["codes"]) & foreign and not set(f["codes"]) & hero_codes:
        msg = "contains a different hero: " + ", ".join(list(f["codes"])[:2])
        if not hint:
            return 0, "missing", [msg]
        notes.append(msg + " (file name says otherwise)")   # contradictory evidence: keep, but warn
    built = valid_date(pkg["built"]); year = int(built[:4]) if built else 0
    age = {2026: 40, 2025: 34, 2024: 26, 2023: 18}.get(year, 8 if year else 12)
    if hero_kind:
        content = 22 * f["model"] + min(15, f["fx"]) + 8 * f["ui"] + 5 * f["audio"] + 5 * f["tiers"]
        if not f["model"]: notes.append("no hero model")
        if not f["fx"]: notes.append("no skill effects")
        partial = not f["model"] or not f["fx"]
    else:
        content, partial = 60, False
    if f["manifest"]:
        content -= 10; notes.append("overwrites game manifest files")
    if f["shared"]:   # these go stale with the next game update and can break other heroes
        content -= 15; notes.append("overwrites shared game files")
    if f["odd_root"]:
        content -= 5; notes.append("stray files: " + ", ".join(f["odd_root"][:2]))
    if year and year < 2023: notes.append(f"built {built}")
    return max(1, content + age), "partial" if partial else "old" if year and year < 2023 else "good", notes

def main(v2=False):
    catalog_name = "catalog-v2.json.gz" if v2 else "catalog.json.gz"
    dumps_name = "dumps-v2.json" if v2 else "dumps.json"
    src, idx = load(DATA / "sources.json"), load_index()
    low = {r.lower(): r for r in src}
    dead = load(DATA / "dead_urls.json", {})   # "repo/path" that failed the last URL check (see verify_urls.py)
    for r, s_ in src.items():
        for path in [p for p in s_["files"] if f"{r}/{p}" in dead]:
            del s_["files"][path]
    by_blob = defaultdict(list)   # blob -> every (repo, path, size) that holds the exact same file
    for r, s_ in src.items():
        if s_.get("alive") and s_.get("commit"):
            for path, (size, sha) in s_["files"].items():
                if path.lower().endswith(".zip"):
                    by_blob[sha].append((r, path, size))
    match, by_tier = load(DATA / "matches.json", {}), load(DATA / "matches_tier.json", {})
    by_content = load(DATA / "matches_content.json", {})
    heroes = fixes.apply(load(CATALOG / "heroes.json"))
    built = load(DATA / dumps_name, [])
    dumps = {(x["hero"], x["skin"]): x for x in built if not x.get("form")}
    used_dumps = []
    art = load(DATA / "artwork.json", {})
    focus = load(DATA / "art_focus.json", {})   # {art file: where the face is, 0 left .. 1 right}; new art stays centred
    for h in heroes:
        h["heroInfo"]["art"] = art.get(h["heroInfo"]["name"]) or ""
        h["heroInfo"]["artFocus"] = focus.get(h["heroInfo"]["art"].split("/revision/")[0].rsplit("/", 1)[-1], 0.5)

    prev = previous_packages(catalog_name)

    def pref(c):
        """Tie-break between equal candidates: the same file in 2+ owners' repos, then a repo pushed in 2025-2026."""
        owners = {r.split("/")[0].lower() for r, _, _ in by_blob.get(c[3], [])}
        return (len(owners) >= 2, src[c[0]].get("pushed_at", "") >= "2025")

    def alt_urls(sha, repo):
        """Up to 2 URLs of the identical file in other owners' repos (newest push first)."""
        seen, out = {repo.split("/")[0].lower()}, []
        for r, path, _ in sorted(by_blob.get(sha, []), key=lambda x: src[x[0]].get("pushed_at", ""), reverse=True):
            o = r.split("/")[0].lower()
            if o not in seen:
                seen.add(o); out.append(raw_url(r, path, src[r]["commit"]))
            if len(out) == 2:
                break
        return out

    def locate(url):
        p = url and parse(url); r = p and low.get(p[0].lower())
        f = r and src[r]["files"].get(p[1])
        if f:
            return (r, p[1], f[0], f[1])
        # Source file is gone: use the identical file (same blob) from another repo, if the published one had one.
        old = p and prev.get((p[0].lower(), p[1]))
        if old and old[1]["blob"] in idx:
            copies = [c for c in by_blob.get(old[1]["blob"], []) if src[c[0]]["alive"]]
            if copies:
                r2, p2, size2 = max(copies, key=lambda c: src[c[0]].get("pushed_at", ""))
                return (r2, p2, size2, old[1]["blob"])
        return None

    def hint(loc, name):
        flat = lambda x: re.sub(r"[^a-z0-9]", "", x.lower())
        return loc and flat(name) in flat(loc[1])

    packages, changes, gone, stats = {}, [], [], Counter()

    def use(holder, loc, verdict):
        """Point the entry at an immutable commit URL and record its facts."""
        repo, path, size, sha = loc; score, health, notes = verdict
        url = raw_url(repo, path, src[repo]["commit"])
        holder["sc"] = url
        packages[url] = {"size": size, "blob": sha, "files": len(idx[sha]["files"]), "score": score,
                         "built": valid_date(idx[sha]["built"]), "health": health, "notes": notes,
                         **({"alt": a} if (a := alt_urls(sha, repo)) else {})}

    for h in heroes:  # drop links to skins the hero does not list; of duplicates keep the last
        known = {s["id"] for s in h["skins"]}
        h["defaultSkins"] = list({d["skinInfo"]: d for d in h.get("defaultSkins") or [] if d["skinInfo"] in known}.values())

    votes = {}
    for h in heroes:
        name = re.sub(r"[^a-z0-9]", "", h["heroInfo"]["name"].lower()); v = Counter({name: 1})
        for d in [*(h.get("defaultSkins") or []), *[s for g in h.get("skinToSkin") or [] for s in g]]:
            loc = locate(d.get("sc"))
            if loc and "files" in idx.get(loc[3], {}):
                v.update(list(facts(idx[loc[3]])["codes"])[:1])
        votes[h["heroInfo"]["id"]] = v
    main_code = {i: v.most_common(1)[0][0] for i, v in votes.items()}
    by_code = defaultdict(list)   # hero code -> every readable package that replaces the default slot
    for sha in by_blob:
        pkg = idx.get(sha)
        if pkg and pkg.get("files"):
            f = facts(pkg)
            if f["codes"] and (not f["slots"] or "" in f["slots"]):
                by_code[f["codes"].most_common(1)[0][0]].append((sha, parts(pkg)))

    hero_words = {h["heroInfo"]["id"]: "".join(words(h["heroInfo"]["name"])) for h in heroes}

    def names_other(sha, hid, skin, skins):
        """True if a file name says this is another hero or another skin of the same hero."""
        mine = set(words(skin)) - JUNK
        clash = {w for s in skins if s != skin for w in set(words(s)) - JUNK if len(w) > 3} - mine
        for _, path, _ in by_blob[sha]:
            w = words(path.rsplit("/", 1)[-1][:-4]); flat = "".join(words(path[:-4]))
            if any(len(n) > 3 and n in flat and n not in hero_words[hid] and hero_words[hid] not in flat
                   for i, n in hero_words.items() if i != hid):
                return True
            if set(w) & clash and not set(w) & mine:
                return True
        return False

    def fullest(loc, verdict, codes, foreign, hid, skin, skins, rest):
        """The copy of the same skin with the most models and effects, searched over all packages of the hero."""
        mine = parts(idx[loc[3]]); found = None
        for code in codes:
            for sha, p in by_code.get(code, []):
                if sha == loc[3] or not (gain := fuller(p, mine)):
                    continue
                like = overlap(p, mine)
                if names_other(sha, hid, skin, skins) or any(b == sha or overlap(p, q) >= like for b, q in rest):
                    continue   # it is, or looks at least as much like, another skin of this hero
                v = judge(idx[sha], "skin", codes, foreign)
                if v[0] < verdict[0] - 10 or (v[0] < verdict[0] and gain < 4) or (v[1] != "good" and v[1] != verdict[1]) or len(v[2]) > len(verdict[2]):
                    continue   # never trade a healthy recent build for a much older or flawed one
                c = max(by_blob[sha], key=lambda x: src[x[0]].get("pushed_at", ""))
                key = (gain, v[0], *pref((c[0], c[1], c[2], sha)))
                if not found or key > found[0]:
                    found = (key, (c[0], c[1], c[2], sha), v)
        return found

    for h in heroes:
        info = h["heroInfo"]; names = {s["id"]: s["name"] for s in h["skins"]}
        links = {d["skinInfo"]: d for d in h.get("defaultSkins") or []}
        hid = info["id"]
        cut = fixes.unlinked(info["name"])
        foreign = {c for i, c in main_code.items() if i != hid}
        codes = {c for c, n in votes[hid].items() if n >= 3} - foreign | {main_code[hid]}
        codes |= {re.sub(r"[^a-z0-9]", "", info["name"].lower())}
        held = {i: (c[3], parts(idx[c[3]])) for i, d in links.items()   # what each skin uses now
                if (c := locate(d.get("sc"))) and idx.get(c[3], {}).get("files")}
        for sid, name in names.items():
            label = f"{info['name']} / {name}"; d = links.get(sid)
            if (x := dumps.get((hid, sid))) and (sid, fixes.file_of(x["url"])) not in cut:
                if d is None:
                    d = {"skinInfo": sid}
                    h.setdefault("defaultSkins", []).append(d)
                    stats["added"] += 1
                d["sc"] = x["url"]
                packages[x["url"]] = {
                    "size": x["size"], "blob": x["sha"], "files": x["files"], "score": 100,
                    "built": x["built"], "health": "good", "notes": ["built from the game's own files"],
                }
                used_dumps.append(x)
                continue
            cur = locate(d and d.get("sc")); now = judge(idx.get(cur[3]) if cur else None, "skin", codes, foreign, hint(cur, info["name"]))
            best, how, best_key = None, "", None
            key = f"{info['id']}:{sid}"
            for source, pool in (("name", match.get(key, [])), ("tier", by_tier.get(key, [])), ("content", by_content.get(key, []))):
                for c in pool:
                    pkg = idx.get(c[3])
                    if not pkg or (cur and c[3] == cur[3]) or (sid, c[1].rsplit("/", 1)[-1]) in cut:
                        continue
                    f = facts(pkg) if "files" in pkg else None
                    # Must replace the default slot of this hero, like the app expects.
                    if not f or not f["codes"] or (codes and not set(f["codes"]) & codes) or (f["slots"] and "" not in f["slots"]):
                        continue
                    if source == "tier" and now[0] and now[1] != "old":   # weak name evidence: require shared content
                        mine = {x[2] for x in idx[cur[3]]["files"]}; theirs = {x[2] for x in pkg["files"]}
                        if len(mine & theirs) < 0.25 * len(mine):
                            continue
                    v = judge(pkg, "skin", codes, foreign)
                    key_ = (v[0], *pref(c))
                    if v[0] and (not best or key_ > best_key):
                        best, how, best_key = (c, v), source, key_
            take = best and best[1][0] >= now[0] + (SWITCH_MARGIN if now[0] else 1)
            base = best if take else (cur, now) if now[0] else None
            more = base and fullest(*base, codes, foreign, hid, name, list(names.values()),
                                    [x for i, x in held.items() if i != sid and x[0] != base[0][3]])
            if more and (sid, more[1][1].rsplit("/", 1)[-1]) not in cut:
                best, how, take = more[1:], f"fuller copy, {more[0][0]} more parts", True
            if take:
                if d is None:
                    d = {"skinInfo": sid}; h.setdefault("defaultSkins", []).append(d)
                changes.append((label, now[0], best[1][0], f"{best[0][0]}/{best[0][1]}", how,
                                "added" if not now[0] else "upgraded"))
                use(d, *best); stats["added" if not now[0] else "upgraded"] += 1
            elif now[0]:
                use(d, cur, now)
            else:
                if d is not None:
                    gone.append((label, "; ".join(now[2]), d.get("sc", ""))); d["sc"] = ""
                stats["skins without a package"] += 1
        # Skin-to-skin only where a skin has no default package (none today): no extra downloads otherwise.
        dflt = {d["skinInfo"] for d in h.get("defaultSkins") or [] if d.get("sc")}
        h["skinToSkin"] = [[g[0], *[s for s in g[1:] if s["skinInfo"] not in dflt]] for g in h.get("skinToSkin") or [] if g]
        h["skinToSkin"] = [g for g in h["skinToSkin"] if len(g) > 1]
        for g in h.get("skinToSkin") or []:
            for s in list(g):
                loc = locate(s.get("sc")); v = judge(idx.get(loc[3]) if loc else None, "s2s", codes, foreign, hint(loc, info["name"]))
                if v[0]: use(s, loc, v)
                else:
                    gone.append((f"{info['name']} / {names.get(s['skinInfo'], '?')} (skin-to-skin)", "; ".join(v[2]), s.get("sc", "")))
                    g.remove(s)

    by_id = {h["heroInfo"]["id"]: h for h in heroes}

    # Community/fan-made skins, kept apart from the official list (the app shows them on a Custom tab).
    # See data/custom_skins.json. Each one replaces the hero's default slot, like a dumped skin.
    for x in load(DATA / "custom_skins.json", []):
        h = by_id.get(x.get("hero"))
        if not h or not x.get("url") or not x.get("name"):
            continue
        h.setdefault("customSkins", []).append({
            "name": x["name"], "author": x.get("author", ""), "note": x.get("note", ""),
            "image": x.get("image", ""), "sc": x["url"],
        })
        packages[x["url"]] = {"size": x["size"], "blob": x["sha"], "files": x["files"], "score": 100,
                              "built": x.get("built", ""), "health": "good",
                              "notes": ["custom skin: " + (x.get("author") or "community")]}

    # Transformed forms built from the game files: packages of their own, shown on the app's Transforms tab.
    for x in built:
        h = by_id.get(x["hero"])
        base = h and next((s for s in h["skins"] if s["id"] == x["skin"]), None)
        if not x.get("form") or not base:
            continue
        h.setdefault("transforms", []).append({
            "name": x["title"], "stage": x.get("stage", ""), "base": x["skin"],
            "image": base.get("image", ""), "sc": x["url"],
        })
        packages[x["url"]] = {"size": x["size"], "blob": x["sha"], "files": x["files"], "score": 100,
                              "built": x["built"], "health": "good", "notes": ["built from the game's own files"]}
        used_dumps.append(x)

    lists = {}
    for l in LISTS:
        items = load(CATALOG / f"{l}.json")
        for c in list(items):
            if not c.get("sc"):
                continue
            loc = locate(c["sc"]); v = judge(idx.get(loc[3]) if loc else None, l)
            if v[0]: use(c, loc, v)
            else:
                gone.append((f"{l}: {c.get('title')}", "; ".join(v[2]), c["sc"])); items.remove(c)
        lists[l] = items
    # The app calls this list "newly" and expects title/img; the original file uses skin fields.
    by_skin = defaultdict(list)
    for h in heroes:
        sc = {d["skinInfo"]: d.get("sc", "") for d in h.get("defaultSkins") or []}
        for s in h["skins"]:
            by_skin[s["name"].lower()].append((s.get("image", ""), sc.get(s["id"], "")))
    newly = []
    for s in lists.pop("newly-added-skin"):
        hit = next((x for x in by_skin.get(s["name"].lower(), []) if x[1]), None)
        if hit: newly.append({"title": s["name"], "img": s.get("image") or hit[0], "sc": hit[1]})
    lists["newly"] = newly

    health = Counter(p["health"] for p in packages.values())
    now = datetime.datetime.now(datetime.timezone.utc).replace(microsecond=0).isoformat()
    clean_images(heroes); clean_images(lists)
    if duplicates.run(heroes, packages, idx):   # nothing is written: the published catalog stays
        sys.exit(1)
    cat = {"schema": 1, "generated": now, "heroes": heroes, "lists": lists, "packages": packages}
    out = ROOT / "dist" / catalog_name; out.parent.mkdir(exist_ok=True)
    out.write_bytes(gzip.compress(json.dumps(cat, ensure_ascii=False, separators=(",", ":")).encode(), 9, mtime=0))
    sel = {p["blob"]: {"url": u, "size": p["size"]} for u, p in packages.items()}
    sel.update({x["sha"]: {"url": x["url"], "size": x["size"]} for x in used_dumps})
    n_primary = len(sel)
    save(DATA / ("selection-v2.json" if v2 else "selection.json"), sel, indent=0)

    total = sum(v["size"] for v in sel.values())
    L = ["# Curation report", "", f"Generated {now} by `tools/curate.py`.", "",
         "Scores come from archive contents and dates. They are not in-game tests.", "",
         f"- Selected packages: **{n_primary}** unique files, {total / 1e9:.1f} GB, {sum(bool(p.get('alt')) for p in packages.values())} with a second source",
         f"- Complete {health['good']}, partial {health['partial']}, older build {health['old']}",
         f"- Skins filled from new sources: **{stats['added']}**; upgraded: **{stats['upgraded']}**; still without a package: {stats['skins without a package']}",
         f"- Entries removed as broken or wrong: {len(gone)}", "", "## Changed packages", "",
         "| Skin | Change | Score | New source | Matched by |", "|---|---|---|---|---|"]
    L += [f"| {a} | {t} | {b} → {c} | {s} | {m} |" for a, b, c, s, m, t in sorted(changes)]
    L += ["", "## Removed", "", "| Entry | Reason | Old link |", "|---|---|---|"]
    L += [f"| {a} | {b} | {c or '-'} |" for a, b, c in gone]
    flagged = [(u, p) for u, p in packages.items() if p["notes"] and p["health"] != "old"]
    L += ["", "## Kept with warnings", "", "| Package | Warning |", "|---|---|"]
    L += [f"| {'/'.join(urllib.parse.unquote(u).split('/')[3:5] + [u.rsplit('/', 1)[-1]])} | {'; '.join(p['notes'])} |" for u, p in flagged]
    (ROOT / ("REPORT-v2.md" if v2 else "REPORT.md")).write_text("\n".join(L) + "\n", encoding="utf-8")
    print("\n".join(L[6:10])); print(len(flagged), "kept with warnings;", out.stat().st_size // 1024, "KB catalog; newly", len(newly))

if __name__ == "__main__":
    main(v2="--v2" in sys.argv[1:])
