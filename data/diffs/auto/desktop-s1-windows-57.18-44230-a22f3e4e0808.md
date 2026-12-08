# Sonos S1 Controller for Windows: 57.16-41110 to 57.18-44230

The archive added a distinct historical Windows installer for 57.18-44230. It is **3,488 bytes larger**. The two packages share the S1 family and platform; the newer file was acquired from a different official Sonos delivery path.

| Field | 57.16-41110 | 57.18-44230 |
| --- | --- | --- |
| Catalog build | 57.16-41110 | 57.18-44230 |
| Original filename | Sonos_57.16-41110.exe | 57.18-44230-1-3.exe |
| Package size (bytes) | 37,944,944 | 37,948,432 |
| SHA-256 | 6d6ab25c74caa526d8a45906598b6293e3fbfb8d95af7b306d73dc5ad65d12a2 | a22f3e4e0808df65af7e077da591ead2308672a127887307cbf00b578a88786c |
| Vendor download host | update-software.sonos.com | update.sonos.com |
| Vendor ETag | "d1731d0d0ccb30406ccbc20810a4f5c4-5" | "463f80cb4982e56f07c9001f8f313a14-5" |
| Product family and platform | Sonos S1, Windows | Sonos S1, Windows |
| Container format | EXE | EXE |
| Source response | HTTP 200 | HTTP 200 |
| Current at capture | No | No |
| Internal version metadata | 57.16.41110 | Not recorded |

## Evidence and coverage

- The baseline is the closest earlier verified Windows S1 build in the archive. [Archive receipts](https://github.com/BookCatKid/sonos-firmware-archive/blob/1051c46fab039ac3ff9a7213a1f517f647b5a4ac/data/apps/desktop-archive.json) agree with the release sizes and digests for both packages: [older installer](https://github.com/BookCatKid/sonos-firmware-archive/releases/download/apps-s1-windows/Sonos_57.16-41110--6d6ab25c74ca.exe) and [newly archived installer](https://github.com/BookCatKid/sonos-firmware-archive/releases/download/apps-s1-windows/57.18-44230-1-3--a22f3e4e0808df65af7e077da591ead2308672a127887307cbf00b578a88786c.exe).
- Vendor receipts: [older download](https://update-software.sonos.com/software/wzhipjet/Sonos_57.16-41110.exe) and [newer download](https://update.sonos.com/firmware/Prod/57.18-44230-v11.11-rdiahrpn-GA-1/57.18-44230-1-3.exe). The newer receipt is associated with a Sonos production update manifest; the different host and ETag identify the delivery objects, not an application behavior change.
- Of 11 listed fields, 6 changed, 4 were unchanged, and 1 was not comparable. The newer receipt lacks embedded version evidence. No paired component inventory, permissions or dependency inventory, signature comparison, or attributable release notes are recorded for these exact packages. Internal file and behavior changes are not established.
