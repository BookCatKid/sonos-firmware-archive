# Model-key handling

This archive records verified Sonos model-key identities used to decrypt
historical firmware containers:

| Package family | Recipient fingerprint | Coverage in this archive |
|---|---|---|
| Model 1 / legacy ZonePlayer family | `21e7b8c8199c8d6442d2a0a7a4e776c4efd4319c` | All four preserved encrypted model-1 packages |
| Model 8 / Play:1 family | `346ce6e38225ca8177024fbebfaad7043344b3bd` | Archived model-8 packages |
| Model 9 / Playbar family | `12e82a182af27801eba0ff3c94e8e649ed962dbb` | Archived model-9 packages |
| Model 12 legacy family | `e35f7c21c0ec00a768bfbd364a9a105cf300f023` | All 16 preserved encrypted model-12 packages |
| Model 13 / Encore (Play:5 Gen 2) | `87da92d5173e329c366300810f9d94f525bf2d65` | Key recovered for 47 preserved encrypted packages; one locally decrypted and verified |
| Model 16 legacy family | `fd88f2642a9c89a44747c7b4342cdb483fe1d437` | All four preserved encrypted model-16 packages |
| Model 17 legacy family | `f2acc70d8db3ee388c534d99d4bff64d9dab8154` | All 17 preserved encrypted model-17 packages |
| Model 26 / Tupelo (Sonos One) | `b271039ff7ab0f3d395039f1f079ff71af9dea71` | Key recovered for 29 preserved encrypted packages; two locally decrypted and verified so far |

The fingerprints are SHA-1 values of the public-key representation carried in
the package envelope. They allow an independent reviewer to identify which
key family was used.

At the 2026-09-09 snapshot, the archive held 399 encrypted packages across
33 recipients, with six recovered keys covering 73 packages. The current
ledger contains **10 recovered recipients** (models 1, 8, 9, 12, 16, 17, 26,
27, 28, and 35), with **24 recipient groups still missing**; the recovered
model-13 key is registered by the firmware worker. Model-26 and model-13
firmware have each been locally verified by extraction of preserved packages;
coverage by key must not be confused with published raw images. See
`data/key-recovery-ledger.json` for the current exact package list.

An older model-2 package (`25.2-50130`) establishes the lower boundary of the
legacy updater-wrapper technique. Its Renesas SH updater contains the same
misspelled no-op-update marker seen in later updaters, but the bytes following
it are ordinary diagnostic strings rather than a 1,264-byte encrypted key
wrapper. Complete 16-bit searches under both byte orders produced no RSA
candidate, and package model 2 has no encrypted recipient group in the archive
ledger.

## How the key identities were recovered

### Model 8 / Play:1

The starting artifact was the public historical Fenway/Play:1 root filesystem
for `34.16-37101`, specifically its PowerPC `/bin/upgrade` program. That
updater contains an encrypted PKCS#8 model-key wrapper. Local reverse
engineering of its updater path established the legacy model-8 wrapper format
and reproduced the updater's deterministic decryptor inputs from the updater's
own manufacturing-structure constants and documented system-word behavior.

Decrypting the wrapper produced an RSA-2048 private key. Its public-key
fingerprint is `346ce6e38225ca8177024fbebfaad7043344b3bd`, exactly matching the
recipient ID in every encrypted archived model-8 OTA. The result was validated
against the independently retained `86.8-78270-1-8` package: decrypting its
preinstall, kernel, and rootfs reproduced these known SHA-256 values:

| Component | SHA-256 |
|---|---|
| Preinstall | `feddb7ad14034b06c316ccbed244a11925093a882a9d7bd81ea64a61364cbe70` |
| Kernel | `e7e92b4d79f2a3bfef22c165b2bacdda226fb72a31039d77145d06e308fe9254` |
| Rootfs | `f6fdba2289d1d99cf622c5dd83f6907d749c7edb874a5213bde6d5d3a54c0b54` |

That same recipient ID remains stable across all 14 archived encrypted
model-8 packages, which is why the resulting key can decrypt the historical
model-8 batch.

### Model 9 / Playbar

The starting artifact was the public historical Playbar `34.16-37101` updater
chain. Its updater and model-specific support material expose an encrypted
model-key wrapper. Local analysis recovered the associated wrapper, public-key
material, and password input, then decrypted the wrapper into an RSA-2048 key.

The recovered key's public-key fingerprint is
`12e82a182af27801eba0ff3c94e8e649ed962dbb`, exactly matching every encrypted
archived model-9 OTA envelope. It was validated first on the model-9
`34.16-37101` package and then on `86.8-78270-1-9`; the latter produced the
cataloged Playbar kernel, rootfs, preinstall script, and device-payload hashes.
The same recipient ID is stable across all 14 archived model-9 versions.

### Model 12

Model 12 uses the same legacy cryptographic construction, but its wrapper is
not adjacent to the updater log-message marker. MIPS disassembly identifies a
1,264-byte wrapper at file offset `0x19300`. An exhaustive bounded search of
all 65,536 possible 16-bit system words found exactly one valid RSA key:
system word `0x0000`, recipient
`e35f7c21c0ec00a768bfbd364a9a105cf300f023`. The recipient matches all 16
preserved encrypted model-12 envelopes, and the key decrypted all 48 payload
components. The pre-upload audit found none of those exact plaintext
filenames in their releases; server sizes and SHA-256 values were reconciled
after upload. See
[`data/decryption-runs/2026-09-09-new-model12.json`](../data/decryption-runs/2026-09-09-new-model12.json).

### Model 1 / legacy ZonePlayer

The plaintext `34.16-37101` model-1 package contains a Renesas SH updater and
a 1,264-byte wrapper at file offset `0xe528`. Headless Ghidra analysis showed
that its seed construction is the same legacy MDP/RSAref selection performed
in native SH little-endian order. An exhaustive search found exactly one valid
system word, `0x0000`, and recovered recipient
`21e7b8c8199c8d6442d2a0a7a4e776c4efd4319c`. That recipient matches all four
preserved encrypted model-1 packages. The resulting 12 components were
uploaded to their matching releases and reconciled by server-reported size and
SHA-256. See
[`data/decryption-runs/2026-09-09-new-model1.json`](../data/decryption-runs/2026-09-09-new-model1.json).

### Model 5 / ZoneBridge (recovery path established, key still missing)

Static analysis of the plaintext `34.16-37101` model-5 MIPS updater identified
the complete seed construction for its 1,264-byte wrapper at file offset
`0x16880`. The updater reads exactly `0x4000` bytes from `/dev/mtd/0`, hashes
them with SHA-256, and then overlays these bytes in the 32-byte digest:

| Seed bytes | Value |
|---|---|
| `0..1` | MDP1 bytes `0x2e..0x2f` (`20`) |
| `2..7` | SHA-256 digest bytes `2..7` |
| `8..11` | MDP1 magic from offset `0`, big-endian (`ce10e47d`) |
| `12..15` | MDP1 model from offset `8`, big-endian (`00000005`) |
| `16..25` | MDP1 bytes `0x24..0x2d` (`Copyright `) |
| `26..31` | SHA-256 digest bytes `26..31` |

That seed drives the same CTR-DRBG, AES-CBC, and PKCS#12 wrapper chain used by
the recovered legacy families. The implementation and a synthetic end-to-end
test are checked in, but the actual private key cannot be recovered without
the exact first 16 KiB from a matching authorized model-5 `/dev/mtd/0` image.
A public model-8 flash prefix and every plausible package-contained substitute
tested so far fail to decrypt the wrapper, so no model-5 key is claimed. The
search now also covers every 16-KiB-aligned position in the public ZP120
Wembley NOR and NAND dumps: 2,116 positions, 1,369 unique blocks, and no
match. The public Sub Gen1 `mtdblock0` reduces to the already rejected Fenway
reference; its MDP1 model field reads `8`, confirming that dump family maps to
the recovered model-8 recipient rather than any missing group. The scan also
covers every aligned block inside the preserved plaintext
`34.16-37101-1-5.upd` itself (255 unique prefixes — the boot block is not
embedded in its own update package) and all six public AR231x/AR531x RedBoot
ROM images published on the OpenWrt mirror (15 unique prefixes, no match).
The model-5 rootfs confirms the device is the AR531x-based ZB100 with an SPI
flash parsed by a RedBoot FIS table, so the required prefix is a
Sonos-specific ZoneBridge boot block; generic reference RedBoots do not match.
These negatives rule out the remaining public cross-model shortcuts but do not
replace the required ZoneBridge boot block.

The official Sonos `linux-2.4.25` source resolves an important ambiguity in
that requirement. Its model-5-era RedBoot parser explicitly registers MTD
partition zero as `whole flash`, while the separate AR531X MDP driver locates
the manufacturing page by its `Mfr Data Page` partition name. A public Fenway
image independently has MDP1 magic at offset `0x4000`. Therefore the bytes
hashed by the updater are the flash's model-stable leading boot block, not a
per-device MDP secret. A compatible ZoneBridge boot/whole-flash image should
be sufficient; no write access to a device is required by the offline tool.

Once that exact prefix is available, the offline reproduction command is:

```bash
sonos-fw recover-legacy-updater-key /path/to/model5/upgrade \
  --model 5 --byte-order big --wrapper-offset 0x16880 \
  --mtd-prefix /secure/model5-mtd0-first-16k.bin \
  --expect-recipient MODEL5_RECIPIENT_SHA1 \
  --output /secure/model5-private.pem
```

For collections of possible bootloader or whole-flash images,
`scripts/recovery/test_legacy_flash_prefixes.py` recursively tests the first and last
16 KiB of every eligible file, or every 16-KiB-aligned block with
`--all-aligned`. It deduplicates identical blocks, prints only successful
recipient IDs, and never writes recovered private-key material.

### Models 16 and 17

The plaintext `34.16-37101` packages for models 16 and 17 contain PowerPC
`/bin/upgrade` binaries with 1,264-byte encrypted private-key wrappers. Static
analysis established that both updaters construct the same deterministic
32-byte entropy input from fixed MDP/RSAref fields, the package-model number,
and system word `0x1996`. They feed that input to Mbed TLS AES-256 CTR-DRBG,
use its first two blocks as an AES-CBC IV and key, and synthesize a 31-byte
password for a PKCS#12 SHA-1/RC4 encrypted PKCS#8 object.

The checked-in implementation independently reproduces that construction. It
recovers RSA-2048 keys whose fingerprints are
`fd88f2642a9c89a44747c7b4342cdb483fe1d437` for model 16 and
`f2acc70d8db3ee388c534d99d4bff64d9dab8154` for model 17. Those are exact
matches for their encrypted OTA envelopes. The keys successfully decrypted
all 21 preserved packages for the two recipients, yielding 63 components;
their hashes and publication results are recorded in
[`data/decryption-runs/2026-09-08-new-model16-model17.json`](../data/decryption-runs/2026-09-08-new-model16-model17.json).

This recovery is reproducible from an authorized copy of either plaintext
updater without placing private key material in the repository:

```bash
sonos-fw recover-legacy-updater-key /path/to/upgrade \
  --model 16 \
  --expect-recipient fd88f2642a9c89a44747c7b4342cdb483fe1d437 \
  --output /secure/model16-private.pem
```

### Model 13 / Encore (Play:5 Gen 2)

On 2026-12-27, an owned Play:5 (Gen 2) on firmware `84.1-63110` was used to
unwrap the CAAM-protected model key from its MDP3 manufacturing data. The
20,992-byte `/dev/mdp` image carries the model-key field at offset `0x1980`
with header magic `0xF4CCC68D` and a 1,239-byte CAAM SM_SECMEM red blob.
Passing only that blob through the kernel `/dev/caamkeys` interface
(`CAAMKEYS_IOCTL_ENC_DEC`, command `0xC0006A01`) with the `model` key modifier
returned 1,191 bytes of PKCS#1 RSA-2048 DER private-key material. Its public
fingerprint is `87da92d5173e329c366300810f9d94f525bf2d65`, matching every
preserved model-13 envelope.

`sonos-fw key-id` confirms the fingerprint, and the recovered key decrypted
`86.8-78270-1-13.upd` into valid preinstall, kernel, and SquashFS rootfs
components. The private PEM is not committed; the archive workflow receives
it through the `SONOS_MODEL_13_PRIVATE_KEY` repository secret.

### Model 26 / Tupelo (Sonos One)

On 2026-11-05, Peter Geissler (`blasty`) responded to the archive's
[request](https://github.com/blasty/sonos/issues/1#issuecomment-6653881846)
with the 2,048-byte `mdp3_model_private_key` field from his Tupelo demo unit.
The 256-byte OTP from the same unit had already appeared in slide 52 of his
HITB Amsterdam 2023 talk. Reproducing the `sonostool` AES keystream construction
from those exact inputs yielded an RSA-2048 private key with recipient
`b271039ff7ab0f3d395039f1f079ff71af9dea71`.

Unlike the legacy models, this key is **not** recovered from the plaintext
`34.16-37101` updater. Instead, the Amlogic-specific script validates two
published input files and uses the same shared `mdp.py` decryptor as the
existing CLI. It requires no manufactured MDP3 header or fake model identity:

```bash
sonos-fw recover-amlogic-mdp-key data/key-material/model26/mdp3-model-key.bin --field-only --otp data/key-material/model26/otp.bin --expect-recipient b271039ff7ab0f3d395039f1f079ff71af9dea71 --output /secure/model26-private.pem
```

The original input sources, binary SHA-256 values, complete derivation, and
validation against the real `57.14-37030-1-26` and `97.1-80312-1-26`
firmware packages are documented in
[`docs/model26-recovery.md`](model26-recovery.md). Both recovered SquashFS
filesystems validated; the remaining 27 preserved encrypted packages have not
yet been decrypted, and no new plaintext assets have been uploaded to Releases.
Both published input-file copies are tracked with verified SHA-256 values,
so the command works in a clean checkout.

## Archive evidence

For every extracted component, the repository stores its source package,
envelope recipient fingerprint, byte size, and SHA-256 hash in `data/raw/`
and `data/catalog.json`. The raw component is hosted beside its encrypted OTA
in the corresponding private GitHub Release.

## Where the missing keys may come from

Update 2026-09-03: each encrypted envelope names an RSA-2048 recipient, so
decryption requires the matching private key. The public `sonostool` source
(`blasty/sonos`) validates one concrete recovery layout for its hardcoded
`SONOS_MODEL = 26` target: a 16 KiB `MDP3` region with an RSA blob at offset
`0x0780`, encrypted under an OTP/eFUSE-derived AES key
(`SHA256(OTP[0xD0:0xE0])[:16]`). That layout is not evidence that every Sonos
package model stores its key the same way. At that 2026-09-03 snapshot, no
published private keys were found for missing recipients (Fenway repo is
model-8 only;
`trulyspinach/sonor` includes public Sub Gen1 MTD dumps, but the published
sample contains only MDP1 and no MDP3/model-private-key field;
`darkarnium/sonor` documents the S18-One MDP/OTP layout but publishes console
logs and scripts, not raw MDP or OTP bytes; `blasty/sonos` then shipped tooling
without the matching MDP field; `systemcrash/sonos-firmware` ships packages and
manifests). This is a historical search result: model 26 was recovered on
2026-11-05 after blasty supplied the missing field. Known
public access techniques are useful leads, not interchangeable key-recovery
recipes: Fenway/MPC8314 UART plus diagnostic firmware and `mdputil`; Amlogic-
era EL3 OTP dumping plus `sonostool` (HITB Amsterdam 2023); Sonos One Gen 2
PCIe DMA root shell (Synacktiv, 2021); and Sonos One / Era 100 OTA and secure-
boot research (NCC Group, BlackHat USA 2024). The NCC secure-boot finding was
published as CVE-2023-50810 (Sonos advisory 2024-0001): an unchecked U-Boot
`setenv("bootargs")` plus an unexpectedly loaded stored environment grants
kernel-privileged code execution on pre-15.9 (S2) / 11.12 (S1) firmware. The
advisory's product list covers confirmed package models 13 (ENCORE / Play:5
Gen 2) and 26 (TUPELO / One), plus Playbase, Play:1, One SL, and Amp — so an
owned Encore unit below 15.9 can run the read-only CAAM unwrap without
hardware modification. The GPL 7.3
`sonos_unlock` sources additionally document Sonos's own signed-unlock-token
channel (`mdp3_auth_sig` over serial + authorized flags + a fuse anti-
rollback counter), which legitimately grants the same access. Every hardware
generation still
needs model-specific validation.

Update 2026-09-21: the plaintext `10.20-75300` model-27 updater was examined
and ruled out as a key source. It predates the envelope scheme entirely — its
imports contain no AES/RSA/MDP routines and it has no embedded 1,264-byte
wrapper. Instead it references an on-device `upgradekey.priv` file and the
RSA-1024 signature key `/etc/upgradekey.pub` (whose fingerprint does not
match the model-27 envelope recipient `c9d56d385d3e0449fcc91dd57c315b387dbfa873`).
Recovering model 27 therefore needs the private-key file or MDP field from an
authorized device, after which the standard envelope path applies to its 16
preserved packages. A companion sweep also scanned every locally held ELF
binary (463 files, including every retained updater, `mdputil`, `keyval`,
`anacapad`, and all extracted-rootfs libraries) for a legacy wrapper
decrypting under any missing model with either known system word, plus every
local artifact for stray RSA private keys or public keys matching the 28
missing recipients — all negative. See the model-27 and cross-binary sections
of `recovery-work/candidates/README.md`.

The GPL 10.6 `includes1/mdp.h` groups the missing models by platform
evidence (codename map in [`docs/model-map.md`](model-map.md)): model 5
(LINK) is the only remaining legacy-updater path; models 13 (ENCORE), 14
(SOLBASE, with an `IMX6SX` revision marker), 20 (ROYALE), and 22
(PARAMOUNT, with an `MP_SOLOX` revision marker) are the i.MX6/CAAM
family; models 25 (DHUEZ) and 26 (TUPELO) are the publicly evidenced
Amlogic MDP3/OTP family; model 27 (APOLLO) is the pre-envelope key-file
design; and models 21, 23, 24, 28–32 plus the unnamed 33–52 are
secure-boot-era devices whose storage layout still needs model-specific
evidence. The model-specific cautions in this document apply per row of
that map. UPD capability flags since put names on nine more models
(28 KAPITAL, 33 MONACO, 35 BRAVO, 36 FURY, 38 OPTIMO/RAVEN, 40 PRIMA,
46 PALLAS, 51 MOJAVE, 52 GAMBIT — see `docs/model-map.md`); model 51
(MOJAVE) is notable because its `A113X2_2025_BL31` flag places it on the
Amlogic A113X2, making it a third candidate for the MDP3/OTP family if a
matching authorized dump ever appears.

The GPL 7.3 release assets (`includes1/2`, `sbclib`, `event_reporter`,
`fscrypt` tarballs, fetched from this repository's own `gpl-7.3` GitHub
release after the live Sonos URLs returned 403) were also audited: the
7.3 `mdp.h` matches the 2016 fenway copy (models through 22 only),
`sbclib` is the SBC Bluetooth audio codec (not a boot library), and
`fscrypt` is the same LUKS/dm update-staging plumbing already seen in
14.18 — nothing adds a new key-storage or unwrap path.

Historical priority order by blocked-package count included models 13, 23,
24, 21, 29, 28, and 26. With model 26's key now recovered, its 27 unprocessed
packages are an extraction/publication backlog, not a missing-key problem.
The exact Move `96.0-79160` package remains unavailable. Private-key PEMs
remain outside Git; the six legacy keys require their corresponding updater
inputs, whereas model 26 can be reproduced from the published MDP field and
OTP; both exact binary inputs are included in the repository.

Model 13 / Encore (Play:5 Gen 2) uses a different path: its MDP3 model key is
a CAAM-wrapped red blob, so a matching authorized i.MX6 unit performs the
unwrap. Do not apply the Amlogic OTP formula to Encore.

Package model 20 (`Royale`) is another i.MX6 SoloX/CAAM platform; one
verified recovery would cover 17 preserved model-20 packages.

For the two Amlogic A113 families now backed by model-specific evidence,
[`docs/model26-recovery.md`](model26-recovery.md) documents the **completed,
firmware-validated** Tupelo/model-26 key recovery, while Dhuez/model-25 remains
a hardware-validation candidate. The model-25 route is deliberately not
labeled proven until a matching authorized MDP/OTP capture yields the exact
package recipient and successfully decrypts a preserved UPD.

A retained diagnostic-JFFS file named `private.key` was also audited as a
possible lead. Its fixed-width RSAref structure validates as an RSA-1024
private key, while every encrypted UPD envelope here targets an RSA-2048 model
key. Its public fingerprint matches neither a recovered nor a missing UPD
recipient, so it is a device/application credential and is not imported or
used for firmware decryption.
