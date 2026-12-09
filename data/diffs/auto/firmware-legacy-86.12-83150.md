# Sonos legacy firmware 86.12-83150 compared with 86.11-82170

Sonos lists **86.12-83150** as the legacy system release dated December 2, 2026 in its [system release notes](https://support.sonos.com/en-us/article/release-notes-sonos-system-updates). Those notes do not list legacy component or behavior changes.

At [archive checkpoint 5792632](https://github.com/BookCatKid/sonos-firmware-archive/commit/5792632b80fd6efa8621eca65b8fd7a19567755d), three of eight expected models have verified packages: 8, 9, and 12. Models 13, 14, 17, 20 and 22 were not available for comparison. These pairs use the same legacy stream, package type and model; the GitHub asset digest and size match the archived package inventory.

| Model | Previous bytes | New bytes | Delta | Sections old → new | Verified release assets |
| --- | ---: | ---: | ---: | --- | --- |
| 8 | 21,423,961 | 21,423,961 | +0 | 11 → 11 | [previous](https://github.com/BookCatKid/sonos-firmware-archive/releases/download/firmware-86.11-82170/86.11-82170-1-8--b4774d97c98c7b5279783d9811952f57a1c39d508875bac9bd95472f76aafd0b.upd), [new](https://github.com/BookCatKid/sonos-firmware-archive/releases/download/firmware-86.12-83150/86.12-83150-1-8--94424cbce08beabbe7b8c027353257e4f4701a8fe47cceccc3e67dfde57bed28.upd) |
| 9 | 16,689,123 | 16,693,219 | +4,096 | 11 → 11 | [previous](https://github.com/BookCatKid/sonos-firmware-archive/releases/download/firmware-86.11-82170/86.11-82170-1-9--45cba67242f68606e79becea4b168ecd6e8cd8a901a7e8dbebd42168982fc57b.upd), [new](https://github.com/BookCatKid/sonos-firmware-archive/releases/download/firmware-86.12-83150/86.12-83150-1-9--45bd9e0f223f77d96c7965a62e6feb800eb2f5757268595f8a4768f9beb39765.upd) |
| 12 | 7,493,709 | 7,493,533 | -176 | 10 → 10 | [previous](https://github.com/BookCatKid/sonos-firmware-archive/releases/download/firmware-86.11-82170/86.11-82170-1-12--31ef0ed204b1cf03d814af10afaf23c87ef81c72cf924e609473f47b216aedd8.upd), [new](https://github.com/BookCatKid/sonos-firmware-archive/releases/download/firmware-86.12-83150/86.12-83150-1-12--e415dda6f0d098cd62d94b74d732fea3f4dde4da302768de22fae849e5af557d.upd) |

All three package digests changed. Model 8 stayed the same size, model 9 grew by 4,096 bytes, and model 12 shrank by 176 bytes. The section-type sequence stayed the same on all three packages. A changed inventory label for the same type and index is not evidence of a rename.

## Container comparison

Section numbers and layout come from the existing archive records. Match by position only after verifying the complete type sequence of each pair. Sizes are reported for ordinary public metadata and application sections. Digital-signature data, protected payloads and unrecognized sections are not compared for content. No file-level inventory was available for these newly archived packages; this report does not infer runtime changes.

### Model 8

- Previous package SHA-256: `b4774d97c98c7b5279783d9811952f57a1c39d508875bac9bd95472f76aafd0b` ([inventory](https://github.com/BookCatKid/sonos-firmware-archive/blob/5792632b80fd6efa8621eca65b8fd7a19567755d/data/upd/86.11-82170-1-8.json)).
- New package SHA-256: `94424cbce08beabbe7b8c027353257e4f4701a8fe47cceccc3e67dfde57bed28` ([inventory](https://github.com/BookCatKid/sonos-firmware-archive/blob/5792632b80fd6efa8621eca65b8fd7a19567755d/data/upd/86.12-83150-1-8.json)).

| Index | Section type | Reported label old → new | Stored bytes old → new | Public section comparison |
| ---: | ---: | --- | ---: | --- |
| 0 | 1 | unknown | Not reported | Not compared; type retained |
| 1 | 21 | capabilities | 144 → 144 | Unchanged; payload 128 → 128 bytes |
| 2 | 2 | unknown | Not reported | Not compared; type retained |
| 3 | 2 | unknown | Not reported | Not compared; type retained |
| 4 | 2 | unknown | Not reported | Not compared; type retained |
| 5 | 22 | signature | Not reported | Not compared; type retained |
| 6 | 23 | unknown → application-archive | Not reported | Not compared; type retained |
| 7 | 3 | preinstall | Not reported | Not compared; type retained |
| 8 | 6 | kernel | Not reported | Not compared; type retained |
| 9 | 4 | rootfs | Not reported | Not compared; type retained |
| 10 | 17 | application | 380 → 380 | Changed; payload 364 → 364 bytes |

2 of 11 section contents compared by archived digest: 1 changed, 1 unchanged. No added or removed section types.

### Model 9

- Previous package SHA-256: `45cba67242f68606e79becea4b168ecd6e8cd8a901a7e8dbebd42168982fc57b` ([inventory](https://github.com/BookCatKid/sonos-firmware-archive/blob/5792632b80fd6efa8621eca65b8fd7a19567755d/data/upd/86.11-82170-1-9.json)).
- New package SHA-256: `45bd9e0f223f77d96c7965a62e6feb800eb2f5757268595f8a4768f9beb39765` ([inventory](https://github.com/BookCatKid/sonos-firmware-archive/blob/5792632b80fd6efa8621eca65b8fd7a19567755d/data/upd/86.12-83150-1-9.json)).

| Index | Section type | Reported label old → new | Stored bytes old → new | Public section comparison |
| ---: | ---: | --- | ---: | --- |
| 0 | 1 | unknown | Not reported | Not compared; type retained |
| 1 | 21 | capabilities | 144 → 144 | Unchanged; payload 128 → 128 bytes |
| 2 | 2 | unknown | Not reported | Not compared; type retained |
| 3 | 2 | unknown | Not reported | Not compared; type retained |
| 4 | 2 | unknown | Not reported | Not compared; type retained |
| 5 | 22 | signature | Not reported | Not compared; type retained |
| 6 | 3 | preinstall | Not reported | Not compared; type retained |
| 7 | 6 | kernel | Not reported | Not compared; type retained |
| 8 | 4 | rootfs | Not reported | Not compared; type retained |
| 9 | 13 | device-payload | Not reported | Not compared; type retained |
| 10 | 17 | application | 380 → 380 | Changed; payload 364 → 364 bytes |

2 of 11 section contents compared by archived digest: 1 changed, 1 unchanged. No added or removed section types.

### Model 12

- Previous package SHA-256: `31ef0ed204b1cf03d814af10afaf23c87ef81c72cf924e609473f47b216aedd8` ([inventory](https://github.com/BookCatKid/sonos-firmware-archive/blob/5792632b80fd6efa8621eca65b8fd7a19567755d/data/upd/86.11-82170-1-12.json)).
- New package SHA-256: `e415dda6f0d098cd62d94b74d732fea3f4dde4da302768de22fae849e5af557d` ([inventory](https://github.com/BookCatKid/sonos-firmware-archive/blob/5792632b80fd6efa8621eca65b8fd7a19567755d/data/upd/86.12-83150-1-12.json)).

| Index | Section type | Reported label old → new | Stored bytes old → new | Public section comparison |
| ---: | ---: | --- | ---: | --- |
| 0 | 1 | unknown | Not reported | Not compared; type retained |
| 1 | 21 | capabilities | 144 → 144 | Unchanged; payload 128 → 128 bytes |
| 2 | 2 | unknown | Not reported | Not compared; type retained |
| 3 | 2 | unknown | Not reported | Not compared; type retained |
| 4 | 22 | signature | Not reported | Not compared; type retained |
| 5 | 23 | unknown → application-archive | Not reported | Not compared; type retained |
| 6 | 3 | preinstall | Not reported | Not compared; type retained |
| 7 | 6 | kernel | Not reported | Not compared; type retained |
| 8 | 4 | rootfs | Not reported | Not compared; type retained |
| 9 | 17 | application | 380 → 380 | Changed; payload 364 → 364 bytes |

2 of 10 section contents compared by archived digest: 1 changed, 1 unchanged. No added or removed section types.
