# Sonos S1 Controller for macOS: 57.16-41110 to 57.18-44230

The archive added a distinct historical macOS installer for 57.18-44230. It is **29,012 bytes larger**. The two packages share the S1 family and platform; the newer file was acquired from a different official Sonos delivery path.

| Field | 57.16-41110 | 57.18-44230 |
| --- | --- | --- |
| Catalog build | 57.16-41110 | 57.18-44230 |
| Original filename | Sonos_57.16-41110.dmg | 57.18-44230-1-4.dmg |
| Package size (bytes) | 49,017,378 | 49,046,390 |
| SHA-256 | c1cd7a6e2573e0d046517336f02404befc505567f4ed22f388a0026ecae11b68 | 3ace7d55daa9a66be88ac49cc494fd14949603c586159947d77fc4fc16486abf |
| Vendor download host | update-software.sonos.com | update.sonos.com |
| Vendor ETag | "c67d9224e947aff792969b54987a898a-6" | "85cb6c6f74476a86aa2d89078763d5bf-6" |
| Product family and platform | Sonos S1, macOS | Sonos S1, macOS |
| Container format | DMG | DMG |
| Source response | HTTP 200 | HTTP 200 |
| Current at capture | No | No |
| Internal version metadata | 57.16.41110 | Not recorded |

## Evidence and coverage

- The baseline is the closest earlier verified macOS S1 build in the archive. [Archive receipts](https://github.com/BookCatKid/sonos-firmware-archive/blob/1051c46fab039ac3ff9a7213a1f517f647b5a4ac/data/apps/desktop-archive.json) agree with the release sizes and digests for both packages: [older installer](https://github.com/BookCatKid/sonos-firmware-archive/releases/download/apps-s1-macos/Sonos_57.16-41110--c1cd7a6e2573.dmg) and [newly archived installer](https://github.com/BookCatKid/sonos-firmware-archive/releases/download/apps-s1-macos/57.18-44230-1-4--3ace7d55daa9a66be88ac49cc494fd14949603c586159947d77fc4fc16486abf.dmg).
- Vendor receipts: [older download](https://update-software.sonos.com/software/wzhipjet/Sonos_57.16-41110.dmg) and [newer download](https://update.sonos.com/firmware/Prod/57.18-44230-v11.11-rdiahrpn-GA-1/57.18-44230-1-4.dmg). The newer receipt is associated with a Sonos production update manifest; the different host and ETag identify the delivery objects, not an application behavior change.
- Of 11 listed fields, 6 changed, 4 were unchanged, and 1 was not comparable. The newer receipt lacks embedded version evidence. No paired component inventory, permissions or dependency inventory, signature comparison, or attributable release notes are recorded for these exact packages. Internal file and behavior changes are not established.
