# Sonos 10.4 for Fire OS: first verified archive baseline

Archive run [#57](https://github.com/BookCatKid/sonos-firmware-archive/actions/runs/49049725732) added this historical build. The APK was fetched independently from the [live Sonos download](https://update.sonos.com/software/android/acr/SonosAndroidController104.apk); its byte count and SHA-256 matched both the [catalog receipt](https://github.com/BookCatKid/sonos-firmware-archive/blob/847dd3ad05e44d33c6cd03923dcd651ec0f7a729/data/apps/mobile-archive.json) and [GitHub Release asset](https://github.com/BookCatKid/sonos-firmware-archive/releases/download/apps-fireos-legacy/SonosAndroidController104--8103b96bca9eb6c975ed08ea99642e30486f95ced03eed81f3c1f15dc98c8c36.apk). The archive receipt records signature verification and a matching store signer.

No earlier verified APK with the same package and Fire OS delivery stream is in the catalog. This report establishes the baseline for later comparison; it does not treat existing contents as additions over an older build.

## Package and compatibility

| Field | Verified value |
| --- | --- |
| Sonos filename | `SonosAndroidController104.apk` |
| Android package | `com.sonos.acr` |
| Manifest version name / version code | `10.4` / `521369030` |
| Android minimum / target API | 21 / 28 |
| Native architecture in this APK | `armeabi-v7a` only, 5 libraries |
| Split identity | Standalone APK; no split recorded |
| APK size | 46,897,812 bytes |
| SHA-256 | `8103b96bca9eb6c975ed08ea99642e30486f95ced03eed81f3c1f15dc98c8c36` |

The manifest lists Bluetooth, general location, GPS, and network location as four optional hardware features. These declarations do not establish compatibility with a particular Fire tablet.

## Container and manifest inventory

All 3,586 file entries were counted from the ZIP directory; directories are excluded. No duplicate entry names or ZIP-encrypted entries were observed. Sizes below are uncompressed.

| Container group | Entries | Bytes |
| --- | ---: | ---: |
| `assets/` | 70 | 26,891,489 |
| `res/` | 2,771 | 8,150,773 |
| `lib/` | 5 | 14,089,916 |
| Package root | 16 | 13,695,194 |
| Other directories | 724 | 2,832,394 |
| Total | 3,586 | 65,659,766 |

The root contains two DEX files. The manifest declares 34 activities, 16 services, 8 receivers, and 4 providers. No `uses-library` declaration was present; bundled dependency versions were not inferred.

### Declared permissions (16)

- Location: `ACCESS_COARSE_LOCATION`, `ACCESS_FINE_LOCATION`.
- Network and Wi-Fi: `ACCESS_NETWORK_STATE`, `ACCESS_WIFI_STATE`, `CHANGE_NETWORK_STATE`, `CHANGE_WIFI_MULTICAST_STATE`, `CHANGE_WIFI_STATE`, `INTERNET`.
- Bluetooth: `BLUETOOTH`, `BLUETOOTH_ADMIN`.
- Device and app lifecycle: `RECEIVE_BOOT_COMPLETED`, `VIBRATE`, `WAKE_LOCK`, `FOREGROUND_SERVICE`.
- Storage and messaging: `WRITE_EXTERNAL_STORAGE`, `com.google.android.c2dm.permission.RECEIVE`.

Names without a namespace above use `android.permission.`. A declared permission does not establish that this build exercises it.

## Comparison coverage

- **1 of 1** newly archived packages matched the live Sonos bytes, catalog record, and published asset digest and size.
- **0 of 1** required earlier packages were available in the matching stream. File additions, removals, modifications, renames, unchanged entries, permission changes, and runtime changes are not comparable for this baseline.
- No attributable release notes for this exact APK were found. Contents were not executed or disassembled; the inventory uses ZIP metadata and declarations from the Android manifest.
