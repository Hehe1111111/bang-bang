"""Match opened zips to catalog skins by content (fingerprint, game codes) and by file/folder names.

Writes data/matches_content.json (same shape as matches.json) and data/matches_content_why.json
(skin -> blob -> evidence) for hand checks. Never guesses: a package is matched only when one skin
wins clearly; backups and skin-to-skin zips are skipped.

Evidence, strongest first:
  fingerprint  files (crc+size) shared with a package already linked to that skin; crcs that appear in
               several skins (shared/default files) are ignored, and the winner must beat the runner-up 3:1
  name         skin name words found in the path (typos of one or two letters allowed on long words)
  tier         "starlight", "collector", "kof" ... when the hero has exactly one skin of that tier
The hero comes from the hero_<code>_skin file names inside the zip (the votes curate.py also uses),
from the hero name in the path, or from a hero-id folder; if two of them disagree the zip is dropped.
"""
from collections import Counter, defaultdict
from common import *
from curate import facts, HERO
from find_candidates import words, tier, kind, ALIASES, JUNK, BASIC_NAMES
from inspect_packages import load_index

TIER_WORDS = {"star": "starlight", "kof": "king of fighters", "aspirant": "the aspirants", "aspirants": "the aspirants",
              "recharge": "first recharge", "season": "seasonal", "msc": "msc", "revamp": "updated", "biasa": "basic",
              "normal": "basic"}
MIN_SHARED, WIN_RATIO = 4, 3
SKIP = re.compile(r"skin-?to-?skin|backup|bsckup|bakcup|\bto\b", re.I)


def lev(a, b, cap=2):
    """Edit distance, giving up above cap."""
    if abs(len(a) - len(b)) > cap:
        return cap + 1
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[-1] + 1, prev[j - 1] + (ca != cb)))
        prev = cur
    return prev[-1]


def fuzzy_has(word, text_words):
    """Word is in the text, allowing a typo of 1 letter (6-8 letters) or 2 (9+)."""
    if word in text_words:
        return True
    if len(word) < 6:
        return False
    cap = 1 if len(word) < 9 else 2
    return any(len(t) >= 6 and lev(word, t, cap) <= cap for t in text_words)


def name_hits(skin_words_by_id, text_words):
    """Skin ids whose name words are all in the text; a longer sibling name that also fits wins."""
    flat = "".join(text_words)
    fit = {}
    for sid, need in skin_words_by_id.items():
        if need and (all(fuzzy_has(w, text_words) for w in need) or (len("".join(sorted(need))) >= 6 and "".join(need) in flat)):
            fit[sid] = need
    return [sid for sid, need in fit.items() if not any(need < o for o in fit.values())]


def fingerprint_scores(cand, owners):
    """cand: set of file keys; owners: key -> set of skin keys that own it. -> Counter(skin key -> shared files)."""
    c = Counter()
    for k in cand:
        o = owners.get(k)
        if o and len(o) == 1:
            c[next(iter(o))] += 1
    return c


def fingerprint_winner(scores, cand_size):
    """Clear winner or None: enough shared files, 3:1 over the runner-up, and a real part of the package."""
    top = scores.most_common(2)
    if not top or top[0][1] < MIN_SHARED:
        return None
    second = top[1][1] if len(top) > 1 else 0
    if top[0][1] < WIN_RATIO * second or top[0][1] < 0.1 * cand_size:
        return None
    return top[0][0]


def file_keys(pkg):
    return {f"{f[2]}:{f[1]}" for f in pkg.get("files", []) if f[1] > 64}


def text_words_of(repo, path, with_repo=False):
    parts = path.rsplit("/", 3)[-3:]
    w = []
    for p in parts:
        w += words(p[:-4] if p.lower().endswith(".zip") else p)
    return w


def main():
    src, idx = load(DATA / "sources.json"), load_index()
    heroes = load(CATALOG / "heroes.json")
    low = {r.lower(): r for r in src}

    def locate(url):
        p = url and parse(url); r = p and low.get(p[0].lower())
        f = r and src[r]["files"].get(p[1])
        return f[1] if f else None

    # code -> hero, from packages already linked to the hero (same idea as curate.py)
    votes = {}
    labelled = {}                      # (hid, sid) -> blob
    for h in heroes:
        hid = h["heroInfo"]["id"]; v = Counter({re.sub(r"[^a-z0-9]", "", h["heroInfo"]["name"].lower()): 1})
        for d in h.get("defaultSkins") or []:
            b = locate(d.get("sc"))
            if b and "files" in idx.get(b, {}):
                v.update(list(facts(idx[b])["codes"])[:1]); labelled[(hid, d["skinInfo"])] = b
        votes[hid] = v
    main_code = {i: v.most_common(1)[0][0] for i, v in votes.items()}
    by_code = defaultdict(list)
    for i, c in main_code.items():
        by_code[c].append(i)
    owners = defaultdict(set)
    for k, b in labelled.items():
        for f in file_keys(idx[b]):
            owners[f].add(k)

    info = {}
    for h in heroes:
        hid = h["heroInfo"]["id"]; hw = words(h["heroInfo"]["name"]); key = "".join(hw)
        forms = [" ".join(hw)] + ALIASES.get(key, [])
        skins = {s["id"]: set(words(s["name"])) - JUNK - set(hw) for s in h["skins"]}
        kinds = {s["id"]: kind(s.get("type", "")) for s in h["skins"]}
        tiers = {s["id"]: tier(s.get("type", "")) for s in h["skins"]}
        cnt = Counter(t for t in tiers.values() if t)
        basic = [i for i, k in kinds.items() if k == "basic"] or [i for i, k in kinds.items() if k == "default"]
        info[hid] = {"forms": forms, "skins": skins, "tiers": {t: [i for i, x in tiers.items() if x == t][0] for t, n in cnt.items() if n == 1},
                     "basic": basic[0] if len(basic) == 1 else None, "id": hid}
    hero_forms = {hid: f for hid, f in ((h, i["forms"]) for h, i in info.items())}

    seen, out, why, stats = set(), defaultdict(list), defaultdict(dict), Counter()
    for repo, s in sorted(src.items(), key=lambda kv: kv[1].get("pushed_at", ""), reverse=True):
        for path, (size, sha) in s["files"].items():
            if not path.lower().endswith(".zip") or sha in seen or sha not in idx:
                continue
            pkg = idx[sha]
            if "files" not in pkg or SKIP.search(path.rsplit("/", 1)[-1]) or SKIP.search(repo.split("/")[1]):
                continue
            seen.add(sha)
            f = facts(pkg)
            if not f["codes"]:
                continue
            tw = text_words_of(repo, path); txt = " " + " ".join(tw) + " "
            # hero
            top_code = f["codes"].most_common(1)[0][0]
            h_code = by_code.get(top_code, [])
            h_code = h_code[0] if len(h_code) == 1 else None
            h_path = [hid for hid, i in info.items() if any(f" {x} " in txt for x in i["forms"]) or
                      any(w.isdigit() and int(w) == hid for w in words("/".join(path.split("/")[:-1])))]
            h_path = h_path[0] if len(h_path) == 1 else None
            if h_code and h_path and h_code != h_path:
                stats["hero conflict"] += 1; continue
            fp = fingerprint_scores(file_keys(pkg), owners)
            win = fingerprint_winner(fp, len(file_keys(pkg)))
            hid = h_code or h_path or (win and win[0])
            if not hid or (win and win[0] != hid):
                stats["no hero / fingerprint disagrees"] += 1; continue
            if f["slots"] and "" not in f["slots"]:
                continue
            i = info[hid]
            t2 = " " + " ".join(TIER_WORDS.get(w, w) if w in ("star", "kof", "aspirant", "aspirants", "recharge") else w for w in tw) + " "
            hits = name_hits(i["skins"], set(tw))
            ev = {}
            if len(hits) == 1:
                ev[hits[0]] = "name"
            elif len(hits) > 1:
                stats["ambiguous name"] += 1; continue
            if not hits:
                for t, sid in sorted(i["tiers"].items(), key=lambda kv: -len(kv[0])):
                    if f" {t} " in t2 and not (t == "starlight" and " annual starlight " in t2):
                        ev[sid] = "tier"; break
                if not ev and i["basic"] and any(f" {b} " in txt for b in BASIC_NAMES):
                    ev[i["basic"]] = "basic-name"
            if win:
                if ev and next(iter(ev)) != win[1]:
                    stats["fingerprint vs name conflict"] += 1; continue
                ev = {win[1]: "fingerprint" + ("+" + ev[win[1]] if ev else "")}
            if len(ev) != 1:
                continue
            sid, how = next(iter(ev.items())); k = f"{hid}:{sid}"
            if labelled.get((hid, sid)) == sha:
                continue
            out[k].append([repo, path, size, sha]); why[k][sha] = how; stats[how.split("+")[0]] += 1
    save(DATA / "matches_content.json", out, indent=None)
    save(DATA / "matches_content_why.json", why, indent=None)
    print(f"{len(out)} skins get {sum(len(v) for v in out.values())} content-matched packages;", dict(stats))


if __name__ == "__main__":
    main()
