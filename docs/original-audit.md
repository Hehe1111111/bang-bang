# Yuyu payload source verification

Date: 2026-12-13
Catalan endpoints: `https://luminadata-v2.pages.dev/{heroes,newly-added-skin,emote,trail,recall,elimination,respawn}-bytes.txt`

## Catalog

- `heroes-bytes.txt`: 1,323,864 bytes; SHA-256 `7deffc9a0c6905b128ad0dc777c57f0b48235f5bfc878ddf882f7c6f098ee4d2`
- Re-fetched at 15:23 UTC; byte-identical to the earlier fetch.
- Cloudflare Pages; `ETag: "3b17956f54e71d53f457c5ba61ac25c6"`; `Cache-Control: public, max-age=600`.
- AES-256-CBC, key embedded in APK, static IV, no MAC/signature. Encryption is obfuscation only.

## Payload inventory (from all seven catalogs)

- 2,159 `sc` links used as download URLs:
  - 2,157 point to `.zip`
  - 1 points to a `.jpg` (Edith / Prismatic Sentinel) — will fail injection
  - 1 points to a wiki PNG URL (Hayabusa / Techie Ninja) — will fail injection
- 2,157 hosted on `github.com`; 1 on `raw.githubusercontent.com`; 1 on `static.wikia.nocookie.net`.
- 83 distinct GitHub repos, 9 owners.
- 74 duplicate URLs reused across entries (193 extra references).
- 2,159 = 2157 zip + 2 non-archive. No `http://` links.

### Owner concentration

| Owner | URL refs | Repos |
|---|---:|---:|
| RyuDevGFX | 1,413 (65.4%) | 5 |
| XXXRAINIER09 | 289 | 33 |
| SourceBMT95 | 282 | 8 |
| Hiro161123 | 64 | 6 |
| BANGMAMET1995 | 58 | 12 |
| pleaset | 42 | 13 |
| imoba | 8 (dead) | 4 |
| lanz132 | 1 | 1 |
| Yurimihanki | 1 | 1 |

Top five repos: RyuDevGFX/version2 (724), RyuDevGFX/skin-to-skin-v2 (493), RyuDevGFX/V53 (102),
XXXRAINIER09/All-Version-Ryumoto-Patcher (91), RyuDevGFX/updated-skin-v2 (63).

## Live checks

- Repo page check (83): 79 reachable, 4 dead. All four belong to the `imoba` account; 8 catalog references point there.
- One-payload-per-repo check (83): 78 HTTP 200 `application/zip`; 4 dead `imoba` links; 1 transient timeout (`Hiro161123/Tank`, 15 MB archive).
- Random 120-link sample: 118 HTTP 200 (98.3%), 1 dead (`imoba`), 1 timeout (large archive). All 200 responses were `application/zip`.
- `github.com/.../raw/...` redirects to `raw.githubusercontent.com`.

## Archive inspection (8 samples, one per owner)

- Entries: 14–126 per archive; 2.4–21.9 MB uncompressed.
- Contents: `.unity3d` asset bundles and `.bnk` audio; some `Art/`, `UI/`, `Audio/` directories.
- Path traversal / absolute names: 0.
- Executables or scripts (`.so`, `.dex`, `.apk`, `.sh`, `.exe`, etc.): 0.
- Encrypted entries: 0.
- Compression ratio: 1.0x–2.2x; no zip-bomb characteristics.
- Sample SHA-256 hashes saved in `sample_hashes.json`; archives deleted after inspection.

## Repo activity (mutable `main` links)

- RyuDevGFX/updated-skin-v2: last commit 2026-12-03
- RyuDevGFX/skin-to-skin-v2: 2026-05-30
- RyuDevGFX/version2: 2026-05-21
- RyuDevGFX/UpdatedSkins: 2026-05-12
- XXXRAINIER09/All-Version-Ryumoto-Patcher: 2024-07-17
- Hiro161123/Fighter: 2024-06-07
- SourceBMT95/NEWFIGHTER: 2023-11-24
- BANGMAMET1995/SC_TANK2021: 2021-06-12
- pleaset/NewSkin: 2021-05-08

## Assessment

The live payload pipeline is functional: 98%+ of sampled links resolve to valid ZIPs containing only
Unity game assets. However, sources are unofficial fan-run GitHub accounts, links are mutable branch
URLs, and the app verifies neither payload hashes nor catalog signatures. One owner has already
disappeared (8 broken references), and the dominant owner controls ~65% of all links. A compromised
account or catalog can change what every user downloads with no detection.

## Evidence files

- `payload_sources.json` — full 2,159-entry inventory with catalog/title/URL
- `repo_check.json` — 83 repo page results
- `link_check.json` — 83 representative payload HEAD results
- `sample_hashes.json` — SHA-256 of inspected archives
- `heroes.json` / other `*.json` — decrypted catalogs
