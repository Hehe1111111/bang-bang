"""Hero artwork (500x500 painting) from the public Moonton hero API -> data/artwork.json (name -> url).

If the API fails the old file is kept. Heroes the API knows but heroes.json lacks are added with
minimal fields (the app fills every missing field with a default), so new heroes appear without
waiting for a manual catalog edit.
"""
import re
from common import *

URL = "https://api.gms.moontontech.com/api/gms/source/2669606/2756564"
BODY = {"pageSize": 200, "pageIndex": 1, "filters": [], "sorts": [], "object": []}
HEADERS = {"Content-Type": "application/json", "x-appid": "2669606", "x-actid": "2669607", "User-Agent": "Mozilla/5.0"}


def fetch_records():
    for attempt in range(3):
        try:
            req = urllib.request.Request(URL, data=json.dumps(BODY).encode(), headers=HEADERS)
            with urllib.request.urlopen(req, timeout=60) as r:
                return json.load(r)["data"]["records"]
        except Exception as e:
            print("artwork api failed:", str(e)[:80])
            time.sleep(3 * (attempt + 1))
    return None


def first_url(v):
    if isinstance(v, list):
        v = v[0] if v else ""
    return v if isinstance(v, str) and v.startswith("http") else ""


def parse_records(records):
    """-> {name: {"art": url or '', "id": heroid, "head": url}}"""
    out = {}
    for rec in records or []:
        d = rec.get("data") or {}
        h = (d.get("hero") or {}).get("data") or {}
        name = h.get("name")
        if not name:
            continue
        out[name] = {"art": first_url(h.get("painting")) or first_url(d.get("head_big")) or first_url(d.get("painting")),
                     "id": h.get("heroid"), "head": first_url(h.get("head")) or first_url(d.get("head")),
                     "specialty": h.get("speciality")}
    return out


def add_missing(heroes, found):
    """Append heroes the catalog lacks, with the next free id. Returns the names added."""
    have = {re.sub(r"[^a-z0-9]", "", h["heroInfo"]["name"].lower()) for h in heroes}
    nxt, added = max((h["heroInfo"]["id"] for h in heroes), default=0) + 1, []
    for name, f in sorted(found.items(), key=lambda kv: kv[1]["id"] or 10 ** 6):
        if re.sub(r"[^a-z0-9]", "", name.lower()) in have:
            continue
        spec = f["specialty"]
        spec = "".join(spec) if isinstance(spec, list) else (spec if isinstance(spec, str) else "")
        heroes.append({"heroInfo": {"id": nxt, "name": name, "portraitIcon": f["head"], "price": "", "lane": "", "role": "",
                                    "specialty": spec, "quote": "", "releaseDate": "",
                                    "baseStats": {"hp": "", "mana": "", "physicalAttack": "", "physicalDefense": "", "movementSpeed": ""}},
                       "skill": {"skillCount": 0, "skillType": [], "skillInfo": []},
                       "skins": [], "skinToSkin": [], "defaultSkins": []})
        added.append(name); nxt += 1
    return added


def main():
    records = fetch_records()
    if not records:
        print("keeping the old data/artwork.json")
        return
    found = parse_records(records)
    heroes = load(CATALOG / "heroes.json")
    added = add_missing(heroes, found)
    if added:   # append as text so the rest of the file keeps its exact formatting
        path = CATALOG / "heroes.json"
        text = path.read_text(encoding="utf-8").rstrip()
        assert text.endswith("]")
        extra = ",\n".join(json.dumps(h, ensure_ascii=False, indent=2).replace("\n", "\n  ") for h in heroes[-len(added):])
        path.write_bytes((text[:-1].rstrip() + ",\n  " + extra + "\n]\n").encode("utf-8"))
    art = {n: f["art"] for n, f in sorted(found.items())}
    old = load(DATA / "artwork.json", {})
    for n, u in old.items():            # never lose a known url because the API left it empty today
        if u and (not art.get(n) or "wikia" in u): art[n] = u   # skins.py picks newer art from the wiki
    save(DATA / "artwork.json", art)
    print(f"{len(art)} heroes, {sum(bool(u) for u in art.values())} with art, added to catalog: {added or 'none'}")


if __name__ == "__main__":
    main()
