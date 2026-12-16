# Sonos 27.6: mobile store evidence only

No feature changes independently verified for the iOS or Google Play builds. The listings establish identity and availability only. The separately distributed [Fire OS APKs](fireos-s2-92.01.7-b041b7f3fa5e8.md) were compared directly.

## Supporting store metadata

### Apple App Store (US)

Compared the nearest prior official same-app listing with the current listing. The app name, track ID (1488977981), bundle ID (`com.sonos.SonosController2`), store link, and minimum OS did not change. The captured listing fields are accounted for below.

| Field | Previous | New |
| --- | --- | --- |
| App name | Sonos | Sonos |
| Track ID | 1488977981 | 1488977981 |
| Bundle ID | `com.sonos.SonosController2` | `com.sonos.SonosController2` |
| Store version | 92.0 | 92.1 |
| Release timestamp (UTC) | 2026-12-02 14:20:21 | 2026-12-15 14:30:27 |
| Minimum OS | 18.0 | 18.0 |
| Listed size (bytes) | 223,572,992 | 223,704,064 |
| Listing release notes | Sonos 27.5 heading; generic release-notes pointer | Sonos 27.6 heading; same pointer |


### Google Play (US)

App identity and listing URL stayed the same (`com.sonos.acr2`, S2); both archived listing HTTP statuses were 200. The displayed update date moved from December 1 to December 14, 2026. The observed listing HTML SHA-256 moved from `34abe255b7e56d87fd471bf7d2b926cf6ab760103f5e0488f4c3346cfc358b7f` to `a8fecc9d6a4cd55a4dd85589e018b706d080597d4ed0f192cb8506ad4e1869cb`. This is a page hash, not a package hash. The listing date is not proof that a specific version was delivered.

## What was not compared

No verified IPA or Google Play package for the new versions was available in the checked inputs. Listed size is not a verified payload size; code, assets, permissions, dependencies, and runtime behavior were not compared. The [Fire OS package report](fireos-s2-92.01.7-b041b7f3fa5e8.md) covers a separate distribution stream.

Sources: [Apple lookup](https://itunes.apple.com/lookup?id=1488977981%2C293523031&country=us), [Apple receipt history](https://github.com/BookCatKid/sonos-firmware-archive/blob/7367ae8446d6608190d3b52fa8ae6f2e27dc7d0e/data/apps/apple-app-store-history.json), and [Google Play listing receipt comparison](https://github.com/BookCatKid/sonos-firmware-archive/commit/de1232aa63bd2dff59d663958f8cbd33dedba730).
