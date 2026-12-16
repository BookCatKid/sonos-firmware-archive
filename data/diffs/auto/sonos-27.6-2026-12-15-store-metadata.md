# Sonos 27.6: public mobile release metadata

**Metadata only.** Sonos announced Android 92.01.7 and iOS 92.01.11 on December 15, 2026. The US App Store independently lists iOS version 92.1, with a 131,072-byte increase in listing size and unchanged iOS 18.0 minimum. The US Google Play listing advanced its update date but still showed “Sonos 27.5” in its release text when checked. The Play listing does not verify the version of the delivered package.

## Apple App Store (US)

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

The track URL is the same in both receipts. Sonos names the iOS builds 92.00.38 and 92.01.11 respectively; Apple exposes the shorter store versions, not those build numbers. Sonos specifically describes editing the small Presets widget to choose which presets it displays. S1 remains at 11.16.2 in the same lookup.

## Google Play (US)

App identity and listing URL stayed the same (`com.sonos.acr2`, S2); both archived listing HTTP statuses were 200. The displayed update date moved from December 1 to December 14, 2026. The observed listing HTML SHA-256 moved from `34abe255b7e56d87fd471bf7d2b926cf6ab760103f5e0488f4c3346cfc358b7f` to `a8fecc9d6a4cd55a4dd85589e018b706d080597d4ed0f192cb8506ad4e1869cb`. This is a page hash, not a package hash. The prior/current Sonos Android release identifiers are 92.00.33 and 92.01.7; the listing date and vendor announcement are separate evidence, not proof that a particular Google Play artifact was delivered. The official notes do not itemize an Android-specific change for this release.

## What was not compared

No verified IPA or Google Play package for the new versions was available in the checked inputs. Listed size is not a verified payload size; code, assets, permissions, dependencies, and runtime behavior were not compared. The [Fire OS package report](fireos-s2-92.01.7-b041b7f3fa5e8.md) covers a separate distribution stream.

Sources: [Sonos release notes](https://support.sonos.com/en-us/article/release-notes-sonos-app-updates), [Apple lookup](https://itunes.apple.com/lookup?id=1488977981%2C293523031&country=us), [Apple receipt history](https://github.com/BookCatKid/sonos-firmware-archive/blob/7367ae8446d6608190d3b52fa8ae6f2e27dc7d0e/data/apps/apple-app-store-history.json), [Google Play listing](https://play.google.com/store/apps/details?id=com.sonos.acr2&hl=en_US&gl=US), and [listing receipt comparison](https://github.com/BookCatKid/sonos-firmware-archive/commit/de1232aa63bd2dff59d663958f8cbd33dedba730).
