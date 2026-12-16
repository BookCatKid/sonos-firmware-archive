# Sonos S2 for Fire OS: 92.00.33 to 92.01.7 (package inventory)

**No feature changes verified for Fire OS.** Sonos lists an Android build with the same version number but does not describe Fire OS changes. The package metadata below cannot establish additions, removals, or fixes in the app. See the [27.6 feature notes](sonos-27.6-2026-12-15-store-metadata.md) for platform-specific announcements.

The new APK is **12,288 bytes smaller**. Among 2,874 comparable files, **11 changed and 2,863 matched on ZIP metadata**, with no additions or removals. All 94 compared native-library files matched on the same metadata. The packaged manifest, six DEX entries, compiled resource table, two baseline profile entries, and one debug metadata entry changed. This does not establish what changed at runtime.

## Package identity

Both packages are S2 Fire OS APKs from the same Sonos software host and naming scheme, with package ID `com.sonos.acr2`, no split ID, successful v3 signature verification, and native libraries for `arm64-v8a`, `armeabi-v7a`, `x86`, and `x86_64`. Version 92.00.33 is the nearest earlier verified package in the archive matching this stream and ABI set; this is not a statement about missing releases.

| Field | 92.00.33 | 92.01.7 |
| --- | --- | --- |
| Package version name | `92.00.33-release+20261120.530dc72` | `92.01.7-release+20261209.fe0834b` |
| Package version code | 1270500033 | 1270601007 |
| APK bytes | 262,865,199 | 262,852,911 |
| SHA-256 | `5d134783940f980790834b874b627339c17d16b56c41ccc09265fe394f3331dd` | `b041b7f3fa5e88b2937bcdc635d8306972fc62b7486524706b1d626a33c31a6e` |
| Current in the archive’s acquisition receipt | No | Yes |
| First-party source | [Sonos download](https://update-software.sonos.com/software/7cab555f-d2a9-4222-bac4-c57c0b08e525/Sonos_92.00.33.apk) | [Sonos download](https://update-software.sonos.com/software/d1abf8a0-8518-4e88-97d7-c8178b2fa112/Sonos_92.01.7.apk) |
| GitHub asset | [92.00.33](https://github.com/BookCatKid/sonos-firmware-archive/releases/download/apps-fireos-s2/Sonos_92.00.33--5d134783940f980790834b874b627339c17d16b56c41ccc09265fe394f3331dd.apk) | [92.01.7](https://github.com/BookCatKid/sonos-firmware-archive/releases/download/apps-fireos-s2/Sonos_92.01.7--b041b7f3fa5e88b2937bcdc635d8306972fc62b7486524706b1d626a33c31a6e.apk) |

## Modified entries

Both size columns give bytes. CRC-32 changed for every entry below; the storage or compression method stayed the same.

| ZIP entry | Uncompressed: old → new | Stored: old → new | CRC-32: old → new |
| --- | ---: | ---: | --- |
| `AndroidManifest.xml` | 52,112 → 52,108 | 9,986 → 9,992 | `a972fdb0` → `f71169db` |
| `assets/dexopt/baseline.prof` | 44,391 → 44,184 | 44,391 → 44,184 | `c40a79f8` → `f89f94f3` |
| `assets/dexopt/baseline.profm` | 7,156 → 7,176 | 7,156 → 7,176 | `2de056f9` → `ea091823` |
| `assets/sentry-debug-meta.properties` | 133 → 133 | 112 → 113 | `03109c4b` → `1c6a0219` |
| `classes.dex` | 10,493,408 → 10,411,840 | 5,059,002 → 5,009,541 | `f19714cb` → `99d181af` |
| `classes2.dex` | 2,164 → 2,164 | 1,217 → 1,219 | `56bcb861` → `d6212b44` |
| `classes3.dex` | 12,282,092 → 12,458,224 | 5,253,460 → 5,355,552 | `46f4f197` → `456f7d44` |
| `classes4.dex` | 9,969,216 → 9,877,428 | 3,719,077 → 3,671,386 | `4ac965c3` → `23d87470` |
| `classes5.dex` | 6,491,888 → 6,428,784 | 2,385,167 → 2,353,860 | `2e422ac6` → `61a865b9` |
| `classes6.dex` | 2,277,744 → 2,273,512 | 947,025 → 945,116 | `67e06fe6` → `b721cd82` |
| `resources.arsc` | 8,798,208 → 8,798,160 | 8,798,208 → 8,798,160 | `7a462422` → `6498eb6c` |

## Evidence and coverage

- Both GitHub Release asset sizes and SHA-256 digests match their [archive receipts](https://github.com/BookCatKid/sonos-firmware-archive/blob/11cd8db1bf8ee6322b92e2eb3b9b6d21c77db252/data/apps/mobile-archive.json). Both first-party endpoints separately reported the expected size.
- Read only the ZIP central directories using HTTP byte ranges against the two first-party sources. Matched unique paths and compared uncompressed size, stored size, CRC-32, and compression method. The 2,863 matches are not per-file cryptographic proofs.
- Excluded 175 records per APK, including directory records and signing, sensitive, or opaque entries. No contents were extracted or disassembled. Declared permissions, dependencies, and behavioral differences were not compared; no release notes for these exact packages were used.
