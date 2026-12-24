import base64, gzip, io, json, os, sys, unittest, zipfile
from pathlib import Path
from unittest import mock
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
import common, curate, duplicates, fixes, inspect_packages as ip, discover, guard, verify_urls, artwork, find_candidates, match_content as mc

def pkg(files, built="2026-05", **k):
    return {"files": [[f, 10, "0"] for f in files], "built": built, "size": 1, **k}
FULL = ["Art/android/h/hero_ling_skin_high_add.unity3d", "Art/android/l/ling_skill01.unity3d", "UI/android/a.unity3d"]

class Tools(unittest.TestCase):
    def test_fuller_copy_wins_only_for_the_same_skin(self):
        base = [["Art/android/h/hero_x_skin.unity3d", 900000, "a"]] + [
            [f"Art/android/n/next_x_skill0{i}_fire.unity3d", 20000 + i, "b"] for i in range(5)]
        layer = [[f"Art/android/zzp2_n/zzp2_next_x_skill0{i}_fire_skin12_add.unity3d", 30000, "c"] for i in range(3)]
        p = lambda files: curate.parts({"files": files})
        self.assertEqual(curate.fuller(p(base + layer), p(base)), 3)
        self.assertEqual(curate.fuller(p(base), p(base + layer)), 0)
        repacked = [[n, size + 10, "z"] for n, size, _ in base + layer]          # same skin, new checksums
        self.assertEqual(curate.fuller(p(repacked), p(base)), 3)
        other = [[base[0][0], 700000, "d"]] + base[1:] + layer                    # a different hero model
        self.assertEqual(curate.fuller(p(other), p(base)), 0)
        pack = base + layer + [["Art/android/n/next_x_skill01_fire_skin03_add.unity3d", 20000, "e"]]
        self.assertEqual(curate.fuller(p(pack), p(base)), 0)                      # also replaces another skin

    def test_parse(self):
        self.assertEqual(common.parse("https://github.com/o/r/raw/main/a%20b/c.zip"), ("o/r", "a b/c.zip"))
        self.assertEqual(common.parse("https://raw.githubusercontent.com/o/r/refs/heads/main/x.zip"), ("o/r", "x.zip"))
        self.assertIsNone(common.parse("https://static.wikia.nocookie.net/x.png"))

    def test_zip_directory_matches_zipfile(self):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            for i in range(400): z.writestr(f"Art/android/a/file_{i:04d}_long_name.unity3d", b"x" * i)
        raw = buf.getvalue()
        with mock.patch.object(ip, "fetch", lambda u, a, b: raw[a:b + 1]):
            got = ip.directory("u", len(raw))
        self.assertEqual([f[:2] for f in got["files"]], [[i.filename, i.file_size] for i in zipfile.ZipFile(buf).infolist()])
        self.assertNotIn("flags", got)

    def test_zip_slip_is_rejected(self):
        self.assertEqual(curate.judge(pkg(FULL, flags=["unsafe-path"]), "skin")[0], 0)

    def test_scoring(self):
        new, old = curate.judge(pkg(FULL), "skin"), curate.judge(pkg(FULL, "2020-01"), "skin")
        self.assertGreater(new[0], old[0]); self.assertEqual((new[1], old[1]), ("good", "old"))
        self.assertEqual(curate.judge(pkg(FULL[2:]), "skin")[1], "partial")

    def test_wrong_hero(self):
        self.assertEqual(curate.judge(pkg(FULL), "skin", {"aamon"}, {"ling"})[0], 0)
        self.assertGreater(curate.judge(pkg(FULL), "skin", {"aamon"}, {"nana"})[0], 0)

    def test_catalog_is_consistent(self):
        catalog = os.environ.get("BANG_BANG_TEST_CATALOG", "catalog.json.gz")
        cat = json.loads(gzip.decompress((common.ROOT / "dist" / catalog).read_bytes()))
        links = [d["sc"] for h in cat["heroes"] for d in h.get("defaultSkins") or [] if d["sc"]]
        links += [s["sc"] for h in cat["heroes"] for g in h.get("skinToSkin") or [] for s in g]
        links += [c["sc"] for l in cat["lists"].values() for c in l if c.get("sc")]
        links += [c["sc"] for h in cat["heroes"] for c in h.get("customSkins") or [] if c.get("sc")]
        self.assertGreater(len(links), 1300)
        for l in links:
            p = cat["packages"][l]
            self.assertRegex(p["blob"], "^[0-9a-f]{40}$"); self.assertNotEqual(p["health"], "missing")
            tags = r"skins-[1-6]|dumps" if catalog == "catalog-v2.json.gz" else "dumps"
            self.assertRegex(l, rf"^(https://raw\.githubusercontent\.com/[^/]+/[^/]+/[0-9a-f]{{40}}/|https://github\.com/Hehe1111111/bang-bang/releases/download/(?:{tags})/)")
        self.assertNotIn("luminadata", json.dumps(cat))


class Weekly(unittest.TestCase):
    def test_skin_pack_detection(self):
        self.assertTrue(discover.looks_like_skin_pack(pkg(FULL)))
        self.assertFalse(discover.looks_like_skin_pack(pkg(["readme.txt", "photo.png"])))
        self.assertFalse(discover.looks_like_skin_pack(pkg(FULL, flags=["unsafe-path"])))

    def test_repo_judgement(self):
        self.assertTrue(discover.judge_repo([1], 0, [True, False, True], 5, False)[0])
        self.assertFalse(discover.judge_repo([1], 0, [False, False], 5, False)[0])
        self.assertFalse(discover.judge_repo([1], 0, [True], 0, False)[0])          # nothing new
        self.assertFalse(discover.judge_repo([1], 0, [True], 2, True)[0])           # thin fork
        self.assertFalse(discover.judge_repo([], 0, [], 0, False)[0])

    def test_rejected_repos_are_skipped_until_pushed_again(self):
        today = str(discover.datetime.date.today())
        rej = {"pushed_at": "2026-01-01T00:00:00Z", "checked": today}
        self.assertFalse(discover.stale(rej, "2026-01-01T00:00:00Z"))
        self.assertTrue(discover.stale(rej, "2026-02-01T00:00:00Z"))
        self.assertTrue(discover.stale(None, "x"))
        self.assertTrue(discover.stale({**rej, "checked": "2020-01-01"}, rej["pushed_at"]))

    def test_samples_are_spread(self):
        z = [(f"{i:03d}.zip", 1) for i in range(100)]
        got = discover.pick_samples(z)
        self.assertEqual((got[0][0], got[-1][0], len(got)), ("000.zip", "099.zip", 4))

    def test_guard(self):
        self.assertFalse(guard.lost_too_much(100, 96))
        self.assertTrue(guard.lost_too_much(100, 94))
        self.assertTrue(guard.lost_too_much(100, 0))
        self.assertFalse(guard.lost_too_much(0, 0))

    def test_head_check_needs_200_and_the_right_size(self):
        class R:
            status = 200
            def __init__(self, n): self.headers = {"Content-Length": str(n)}
            def __enter__(self): return self
            def __exit__(self, *a): pass
        with mock.patch.object(verify_urls.urllib.request, "urlopen", lambda *a, **k: R(10)):
            self.assertEqual(verify_urls.head("https://x/y", 10), "ok")
            self.assertEqual(verify_urls.head("https://x/y", 11), "dead")

    def test_image_cleanup(self):
        t = "https://liquipedia.net/commons/images/thumb/8/84/Z.png/475px-Z.png"
        self.assertEqual(curate.clean_url(t), "https://liquipedia.net/commons/images/8/84/Z.png")
        self.assertEqual(curate.clean_url("https://via.placeholder.com/100"), "")
        self.assertEqual(curate.clean_url("https://example.com/a.png"), "https://example.com/a.png")

    def test_artwork_fallback_and_new_heroes(self):
        rec = lambda n, i, painting, big: {"data": {"head_big": big, "hero": {"data": {"name": n, "heroid": i, "painting": painting, "head": "https://h"}}}}
        got = artwork.parse_records([rec("A", 1, "https://p", "https://b"), rec("B", 2, "", "https://b2"), rec("C", 3, "", "")])
        self.assertEqual([got[n]["art"] for n in "ABC"], ["https://p", "https://b2", ""])
        heroes = [{"heroInfo": {"id": 1, "name": "A"}}]
        self.assertEqual(artwork.add_missing(heroes, got), ["B", "C"])
        self.assertEqual([h["heroInfo"]["id"] for h in heroes], [1, 2, 3])
        self.assertEqual(heroes[1]["skins"], [])

    def test_basic_skin_names(self):
        self.assertEqual(find_candidates.kind("Basic Skin"), "basic")
        self.assertEqual(find_candidates.kind("Default Skin"), "default")


class Content(unittest.TestCase):
    def test_fingerprint_picks_the_skin_with_own_files(self):
        owners = {f"c{i}:9": {"A"} for i in range(6)}
        owners.update({f"s{i}:9": {"A", "B"} for i in range(30)})      # shared / default files belong to both skins
        cand = set(owners)
        sc = mc.fingerprint_scores(cand, owners)
        self.assertEqual(mc.fingerprint_winner(sc, len(cand) - 30), "A")

    def test_shared_default_files_do_not_match(self):
        owners = {f"s{i}:9": {"A", "B"} for i in range(40)}
        sc = mc.fingerprint_scores(set(owners), owners)
        self.assertIsNone(mc.fingerprint_winner(sc, 40))

    def test_two_close_skins_are_not_guessed(self):
        owners = {**{f"a{i}:9": {"A"} for i in range(5)}, **{f"b{i}:9": {"B"} for i in range(4)}}
        self.assertIsNone(mc.fingerprint_winner(mc.fingerprint_scores(set(owners), owners), 9))

    def test_typos_and_names(self):
        self.assertTrue(mc.fuzzy_has("seraphim", {"serafhim", "x"}))
        self.assertFalse(mc.fuzzy_has("lion", {"lino"}))             # short words must match exactly
        skins = {1: {"butterfly", "seraphim"}, 2: {"butterfly"}}
        self.assertEqual(mc.name_hits(skins, {"68", "butterfly", "seraphim"}), [1])
        self.assertEqual(mc.name_hits(skins, {"butterfly"}), [2])

    def test_backups_and_skin_to_skin_are_skipped(self):
        for n in ("crane-to-blacklist.zip", "ling backup.zip", "a skin-to-skin.zip"):
            self.assertTrue(mc.SKIP.search(n))
        self.assertFalse(mc.SKIP.search("ling starlight.zip"))

class WikiSkins(unittest.TestCase):
    PAGE = """=== Splash art ===
<gallery>
File:Granger (Death Chanter).jpg|Death Chanter
File:Granger (Thunder Ascendant).png|Thunder Ascendant
File:Granger (Cosmic Finality).jpg|Cosmic Finality
</gallery>
=== Painted skins ===
<gallery>
File:Granger Stormfire.png|Stormfire Ascendant
</gallery>
=== Avatar icons ===
<gallery>
File:Hero791-icon.png|Not A Skin
</gallery>"""

    def test_new_skins_found_and_spelling_variants_ignored(self):
        import skins
        hero = {"heroInfo": {"name": "Granger"}, "skins": [
            {"id": 1, "name": "Death Chanter", "image": "https://liquipedia.net/a.jpg"},
            {"id": 2, "name": "Thunder Ascendants", "image": "https://raw.githubusercontent.com/x/y/a.jpg"}]}
        new, pics = skins.plan([hero], {"Granger": self.PAGE})
        self.assertEqual([(n[1], n[3]) for n in new], [("Cosmic Finality", "New Skin"), ("Stormfire Ascendant", "Painted Skin")])
        self.assertEqual([p[1]["id"] for p in pics], [2])


class Fixes(unittest.TestCase):
    def test_corrections_survive_a_rebuild(self):
        heroes = common.load(common.CATALOG / "heroes.json")
        before = json.dumps(heroes, sort_keys=True)
        fix = fixes.fixes()
        self.assertEqual(before, json.dumps(fixes.apply(heroes, fix), sort_keys=True))
        for h in heroes:
            name = h["heroInfo"]["name"]
            listed = {(s["id"], s["name"]) for s in h["skins"]}
            self.assertFalse(listed & {(x["id"], x["name"]) for x in fix["remove"] if x["hero"] == name})

    def test_a_removed_skin_takes_its_links(self):
        hero = {"heroInfo": {"name": "A"}, "skins": [{"id": 1, "name": "Old"}, {"id": 2, "name": "New"}],
                "defaultSkins": [{"skinInfo": 1, "sc": "x"}], "skinToSkin": []}
        fix = {"remove": [{"hero": "A", "id": 1, "name": "Old"}]}
        fixes.apply([hero], fix)
        self.assertEqual([2, []], [hero["skins"][0]["id"], hero["defaultSkins"]])
        self.assertEqual(["Old"], fixes.dropped_names("A", fix))

    def test_an_unlinked_package_leaves_only_its_own_skin(self):
        hero = {"heroInfo": {"name": "A"}, "skins": [{"id": 1, "name": "One"}, {"id": 2, "name": "Two"}],
                "defaultSkins": [{"skinInfo": 1, "sc": "https://x/a%20b.zip"}, {"skinInfo": 2, "sc": "https://x/a%20b.zip"}]}
        fix = {"unlink": [{"hero": "A", "id": 2, "file": "a b.zip"}]}
        fixes.apply([hero], fix)
        self.assertEqual([d["skinInfo"] for d in hero["defaultSkins"]], [1])


def picture(fill):
    return base64.b64encode(bytes(fill(i // 3 % 8, i // 3 // 8) for i in range(192))).decode()


class Duplicates(unittest.TestCase):
    def hero(self, *skins, **extra):
        return {"heroInfo": {"name": "Ling"}, "skins": [dict(id=i + 1, type="", **s) for i, s in enumerate(skins)], **extra}

    def found(self, hero, hashes=None, packages=None, allow=None, index=None):
        return duplicates.check([hero], packages or {}, hashes or {}, allow or {}, index)

    def test_names(self):
        two = lambda a, b: self.found(self.hero({"name": a}, {"name": b}))
        self.assertTrue(two("Night Shade", "Nightshade Ling"))
        self.assertTrue(two("Blade of Rakshasa", "Blade of Rakshasha"))
        self.assertFalse(two("Ryu (Outfit 1)", "Ryu (Outfit 2)"))
        self.assertFalse(two("Smouldering Fortress", "Sundering Fortress"))

    def test_pictures(self):
        left = picture(lambda x, y: x * 30)
        hashes = {"a": left, "b": picture(lambda x, y: x * 30 + 6), "mirrored": picture(lambda x, y: (7 - x) * 30),
                  "other": picture(lambda x, y: 255 - y * 30), "copy": left}
        two = lambda x, y, allow=None: self.found(
            self.hero({"name": "First", "image": x}, {"name": "Second", "image": y}), hashes, allow=allow)
        recolour = {"pairs": [{"hero": "Ling", "a": "Second", "b": "First"}]}
        for near in ("b", "mirrored"):
            self.assertEqual(len(two("a", near)), 1, near)
        self.assertFalse(two("a", "other"))
        self.assertFalse(two("a", "b", recolour))
        self.assertTrue(two("a", "copy", recolour))     # an identical picture is never a recolour
        self.assertTrue(two("same.jpg", "same.jpg", recolour))

    def test_ids_packages_and_game_skins(self):
        hero = self.hero({"name": "Default"}, {"name": "Red"}, {"name": "Blue"}, {"name": "Green"})
        ours = "https://github.com/Hehe1111111/bang-bang/releases/download/skins-1/feiyan_03.zip"
        hero["defaultSkins"] = [{"skinInfo": 2, "sc": ours}, {"skinInfo": 3, "sc": "https://x/pack.zip"},
                                {"skinInfo": 4, "sc": "https://x/same.zip"}]
        index = {"p": {"files": [["Art/android/zzp1_f/zzp1_feiyan_hit_skin03_add.unity3d"], ["Art/android/h/hero_feiyan_skin.unity3d"]]}}
        packages = {ours: {"blob": "o"}, "https://x/pack.zip": {"blob": "p"}, "https://x/same.zip": {"blob": "p"}}
        out = self.found(hero, packages=packages, index=index)
        self.assertEqual(sum("install the same game skin (03)" in line for line in out), 2)
        self.assertEqual(sum("use the same package" in line for line in out), 1)
        hero["skins"][3]["id"] = 3
        self.assertIn("Ling: skin id 3 is used 2 times", self.found(hero))

    def test_a_final_form_shows_its_base_picture(self):
        hero = self.hero({"name": "Inferno", "image": "a.jpg"},
                         transforms=[{"name": "Inferno (Final form)", "base": 1, "image": "a.jpg", "sc": "t"}])
        self.assertFalse(self.found(hero))
        hero["transforms"].append(dict(hero["transforms"][0], sc="u"))
        self.assertTrue(self.found(hero))

    def test_published_catalogs_have_no_duplicates(self):
        hashes = common.load(duplicates.HASHES, {})
        for name in ("catalog.json.gz", "catalog-v2.json.gz"):
            cat = json.loads(gzip.decompress((common.ROOT / "dist" / name).read_bytes()))
            self.assertEqual(duplicates.check(cat["heroes"], cat["packages"], hashes), [], name)


if __name__ == "__main__":
    unittest.main()
