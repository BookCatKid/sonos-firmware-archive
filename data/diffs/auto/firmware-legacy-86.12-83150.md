# Sonos legacy firmware 86.12-83150 compared with 86.11-82170

Sonos lists **86.12-83150** as the legacy system release dated December 2, 2026 in its [system release notes](https://support.sonos.com/en-us/article/release-notes-sonos-system-updates). Those notes do not list legacy component or behavior changes.

At [archive checkpoint a6e1e0f](https://github.com/BookCatKid/sonos-firmware-archive/commit/a6e1e0f36086c6acfeae1a4c92a30a7742e3eb58), six of eight expected models have verified packages: 8, 9, 12, 13, 14, and 17. Models 20 and 22 were not available for comparison. These pairs use the same legacy stream, package type and model; the GitHub asset digest and size match the archived package inventory.

| Model | Previous bytes | New bytes | Delta | Sections old → new | Verified release assets |
| --- | ---: | ---: | ---: | --- | --- |
| 8 | 21,423,961 | 21,423,961 | +0 | 11 → 11 | [previous](https://github.com/BookCatKid/sonos-firmware-archive/releases/download/firmware-86.11-82170/86.11-82170-1-8--b4774d97c98c7b5279783d9811952f57a1c39d508875bac9bd95472f76aafd0b.upd), [new](https://github.com/BookCatKid/sonos-firmware-archive/releases/download/firmware-86.12-83150/86.12-83150-1-8--94424cbce08beabbe7b8c027353257e4f4701a8fe47cceccc3e67dfde57bed28.upd) |
| 9 | 16,689,123 | 16,693,219 | +4,096 | 11 → 11 | [previous](https://github.com/BookCatKid/sonos-firmware-archive/releases/download/firmware-86.11-82170/86.11-82170-1-9--45cba67242f68606e79becea4b168ecd6e8cd8a901a7e8dbebd42168982fc57b.upd), [new](https://github.com/BookCatKid/sonos-firmware-archive/releases/download/firmware-86.12-83150/86.12-83150-1-9--45bd9e0f223f77d96c7965a62e6feb800eb2f5757268595f8a4768f9beb39765.upd) |
| 12 | 7,493,709 | 7,493,533 | -176 | 10 → 10 | [previous](https://github.com/BookCatKid/sonos-firmware-archive/releases/download/firmware-86.11-82170/86.11-82170-1-12--31ef0ed204b1cf03d814af10afaf23c87ef81c72cf924e609473f47b216aedd8.upd), [new](https://github.com/BookCatKid/sonos-firmware-archive/releases/download/firmware-86.12-83150/86.12-83150-1-12--e415dda6f0d098cd62d94b74d732fea3f4dde4da302768de22fae849e5af557d.upd) |
| 13 | 25,479,875 | 25,479,859 | -16 | 11 → 11 | [previous](https://github.com/BookCatKid/sonos-firmware-archive/releases/download/firmware-86.11-82170/86.11-82170-1-13--80a9b07ee15d81f7699d1b38672014701af8b96d951f56f19e5a90a564d03b3f.upd), [new](https://github.com/BookCatKid/sonos-firmware-archive/releases/download/firmware-86.12-83150/86.12-83150-1-13--ad5f174882e42d860c5222c2573181769a547f8b4d503edf9bffe5c16d930aec.upd) |
| 14 | 21,502,509 | 21,506,605 | +4,096 | 12 → 12 | [previous](https://github.com/BookCatKid/sonos-firmware-archive/releases/download/firmware-86.11-82170/86.11-82170-1-14--322a1fdabf4e080c340e5bd6fa85290618fc8f29c9d4a03925caeaf8059a12a7.upd), [new](https://github.com/BookCatKid/sonos-firmware-archive/releases/download/firmware-86.12-83150/86.12-83150-1-14--ad203cc9dba312011fad56466ac30a1307f77ce20b2e7cf867c37e76d55e08a3.upd) |
| 17 | 20,897,305 | 20,897,305 | +0 | 11 → 11 | [previous](https://github.com/BookCatKid/sonos-firmware-archive/releases/download/firmware-86.11-82170/86.11-82170-1-17--2808a492a67580101cc3521f051cd4de29652c3c1c4f2781a2463edd4265f5a8.upd), [new](https://github.com/BookCatKid/sonos-firmware-archive/releases/download/firmware-86.12-83150/86.12-83150-1-17--8894d2434841c3e16b7e03f573ef883038b4e7604b6546206d443d65f6059853.upd) |

All six package digests changed. Models 8 and 17 stayed the same size. Models 9 and 14 grew by 4,096 bytes each, and models 12 and 13 shrank by 176 and 16 bytes respectively. The section-type sequence stayed the same for all six pairs. A changed inventory label for the same type and index is not evidence of a rename.

## Container comparison

Section numbers and layout come from the existing archive records. Match by position only after verifying the complete type sequence of each pair. Sizes are reported for ordinary public metadata and application sections, plus the container lengths that account for the package-size differences on models 13 and 14. Digital-signature data, protected payloads and unrecognized sections are not compared for content. This comparison is based on container metadata and does not infer runtime changes.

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

### Model 13 (includes Play:5 Gen 2)

- Previous package SHA-256: `80a9b07ee15d81f7699d1b38672014701af8b96d951f56f19e5a90a564d03b3f` ([inventory](https://github.com/BookCatKid/sonos-firmware-archive/blob/ceb31bffd371c2c52e2c2d2297baf1de07fa51f9/data/upd/86.11-82170-1-13.json)).
- New package SHA-256: `ad5f174882e42d860c5222c2573181769a547f8b4d503edf9bffe5c16d930aec` ([inventory](https://github.com/BookCatKid/sonos-firmware-archive/blob/ceb31bffd371c2c52e2c2d2297baf1de07fa51f9/data/upd/86.12-83150-1-13.json)). The complete public Sonos download matched both the catalog and GitHub Release asset.

| Index | Section type | Reported label old → new | Stored bytes old → new | Public section comparison |
| ---: | ---: | --- | ---: | --- |
| 0 | 1 | unknown | Not reported | Not compared; type retained |
| 1 | 21 | capabilities | 144 → 144 | Unchanged; payload 128 → 128 bytes |
| 2 | 2 | unknown | Not reported | Not compared; type retained |
| 3 | 2 | unknown | Not reported | Not compared; type retained |
| 4 | 2 | unknown | Not reported | Not compared; type retained |
| 5 | 22 | signature | Not reported | Not compared; type retained |
| 6 | 3 | preinstall | Not reported | Not compared; type retained |
| 7 | 6 | kernel | 5,538,954 → 5,538,938 | Container length only; 16 fewer stored bytes |
| 8 | 4 | rootfs | Not reported | Not compared; type retained |
| 9 | 15 | protected payload | Not reported | Not compared; type retained |
| 10 | 17 | application | 380 → 380 | Changed; payload 364 → 364 bytes |

2 of 11 section contents compared by archived digest: 1 changed, 1 unchanged. The kernel section is 16 bytes shorter in the container, so the following sections start 16 bytes earlier. No section types were added or removed. No safe file-level comparison is available for this model; these observations do not establish a behavior change.

### Model 14

- Previous package SHA-256: `322a1fdabf4e080c340e5bd6fa85290618fc8f29c9d4a03925caeaf8059a12a7` ([inventory](https://github.com/BookCatKid/sonos-firmware-archive/blob/da674dfdde0b3d204c7425fcc49223af0031b345/data/upd/86.11-82170-1-14.json)).
- New package SHA-256: `ad203cc9dba312011fad56466ac30a1307f77ce20b2e7cf867c37e76d55e08a3` ([inventory](https://github.com/BookCatKid/sonos-firmware-archive/blob/da674dfdde0b3d204c7425fcc49223af0031b345/data/upd/86.12-83150-1-14.json)). Both complete public Sonos downloads matched their catalog receipts and GitHub Release assets.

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
| 8 | 4 | rootfs | 17,158,506 → 17,162,602 | Container length only; 4,096 more stored bytes |
| 9 | 15 | protected payload | Not reported | Not compared; type retained |
| 10 | 16 | metadata | Not reported | Not compared; type retained |
| 11 | 17 | application | 380 → 380 | Changed; payload 364 → 364 bytes |

2 of 12 section contents compared by archived digest: 1 changed, 1 unchanged. No section types were added or removed. The root filesystem section's stored length accounts for the full 4,096-byte package growth, so the following three sections start 4,096 bytes later. No file-level comparison or behavior change is established by this metadata.

### Model 17

- Previous package SHA-256: `2808a492a67580101cc3521f051cd4de29652c3c1c4f2781a2463edd4265f5a8` ([inventory](https://github.com/BookCatKid/sonos-firmware-archive/blob/a6e1e0f36086c6acfeae1a4c92a30a7742e3eb58/data/upd/86.11-82170-1-17.json)).
- New package SHA-256: `8894d2434841c3e16b7e03f573ef883038b4e7604b6546206d443d65f6059853` ([inventory](https://github.com/BookCatKid/sonos-firmware-archive/blob/a6e1e0f36086c6acfeae1a4c92a30a7742e3eb58/data/upd/86.12-83150-1-17.json)). Both complete public Sonos downloads matched their catalog receipts and GitHub Release assets.

| Index | Section type | Reported label old → new | Stored bytes old → new | Public section comparison |
| ---: | ---: | --- | ---: | --- |
| 0 | 1 | unknown | Not reported | Not compared; type retained |
| 1 | 21 | capabilities | 144 → 144 | Unchanged; payload 128 → 128 bytes |
| 2 | 2 | unknown | Not reported | Not compared; type retained |
| 3 | 2 | unknown | Not reported | Not compared; type retained |
| 4 | 2 | unknown | Not reported | Not compared; type retained |
| 5 | 22 | signature | Not reported | Not compared; type retained |
| 6 | 23 | unknown → application-archive | 14,182,416 → 14,182,416 | Label changed; same type, offset, and length. Not a confirmed rename |
| 7 | 3 | preinstall | Not reported | Not compared; type retained |
| 8 | 6 | kernel | Not reported | Not compared; type retained |
| 9 | 4 | rootfs | Not reported | Not compared; type retained |
| 10 | 17 | application | 380 → 380 | Changed; payload 364 → 364 bytes |

2 of 11 section contents compared by archived digest: 1 changed, 1 unchanged. All 11 section types, offsets, and lengths match. The type 23 label changed in the inventory; its content was not compared. No safe file-level comparison is available, and the metadata does not establish a behavior change.
