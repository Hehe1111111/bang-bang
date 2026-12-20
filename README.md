# Bang Bang skins

The skins and the skin list the Bang Bang app reads. The app and its APKs are in [bang-bang-app](https://github.com/Hehe1111111/bang-bang-app/releases).

- Releases `skins-1`, `skins-2`, `skins-3`: skins built from the current game files. `dumps` holds the older builds for app 1.0.2 and older.
- `dist/catalog-v2.json.gz`: the list app 1.0.3 and newer reads.
- `dist/catalog.json.gz`: the list for app 1.0.2 and older. It holds links, not skin files. Every link points at a public source repo, is pinned to a commit and carries a checksum. `alt` lists up to 2 other repos with the identical file.
- `REPORT.md`: what was selected, upgraded, removed or flagged, and why.
- `data/`: source index and the latest source check (`data/monitor.md`).

**Update catalog** runs every week, and by hand. It looks for new repos and new skins, checks every link, replaces dead ones, runs the tests, and publishes only if the result is sound. Installed apps pick the new list up by themselves.

When several copies of one skin exist, they are compared part by part, and the copy with the same hero model and the most models and effects wins. A copy that names or contains another skin or hero is never used.

If this list ever moves, enter the new address in the app under Settings, Skin list address. Installed apps then keep working without an update.

Scores come from archive contents and dates, not from in-game tests. Not affiliated with Moonton; game data and skins belong to their owners.
