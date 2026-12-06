# Static firmware aliases and ConnectX preservation

[Issue #24](https://github.com/BookCatKid/sonos-firmware-archive/issues/24)
identified the official mutable distribution URL
`https://update-firmware.sonos.com/firmware/Prod/JFFS_Static_Link/connectx.upd`.
It serves package-model 17 firmware containing the Anacapa application and other
sections. The same URL can return different contents over time.

## Discovery and preservation

The normal `firmware` target declares the confirmed aliases in `artifact_roots`
in [`config/targets.json`](../config/targets.json). These are mutable protocol
roots, not fixed versions or precomputed checksums. The same worker also walks
Sonos protocol manifests and historical indexes for versioned packages.

The known ConnectX URL supplies the path pattern. Sonos's
[GPL 10.6 headers](https://www.sonos.com/documents/gpl/10.6/includes1.txz)
(`includes1/mdp.h`) independently supply the package-model names and numbers:
`FENWAY` (8), `FILLMORE` (12), and `CONNECTX` (17). The
[GPL 11.1 kernel](https://www.sonos.com/documents/gpl/11.1/linux-2.6.35.txz)
also has `fenway_defconfig` and `fillmore_defconfig`. Applying the known
lowercase basename pattern to those names yielded live Sonos downloads
(`fenway.upd` and `fillmore.upd`), not copies from another archive.

The directory and its adjacent `update.upm` returned HTTP 404 on 2026-12-06.
The same path pattern returned 404 for `zp`, `hh`, `link`, `woodstock`,
`casbah`, `limelight`, and `wembley`, other legacy model names in that header.
Eight named Fenway and Wembley/ConnectX variants also returned 404: `anvil`,
`amoeba`, `anvillp`, `amoebalp`, `avalonproto`, `avalon`, `zps5`, and `eden`.
That checks a bounded set of published names, not every possible alias or every
historical name.

Each capture is hashed in Actions and published before it is marked preserved.
Embedded versions supply identity when the source advertises none. Distinct
contents at the same URL retain distinct immutable assets; existing catalog
identities remain intact.

There is no separate ConnectX acquisition workflow or committed historical URL
list. External collections can help explain discovery algorithms, but the
runtime must find its own leads from protocols and public indexes.

## Extraction

ConnectX uses the same extraction and inventory queues as other UPDs. Workers
retain every available section and supported filesystem member, including
`bin/anacapad`, rather than extracting just that executable. Unknown or encrypted
sections remain attributable to spans of the exact preserved source.

Verified extraction bundles and full inventories go to GitHub Releases. Catalog
references and generated queue state record progress under `data/catalog.json`
and `data/discovery/`. Those records are created by Actions, not supplied as
prerequisites to deployment. Failed decoders and publication attempts remain
retryable; new keys and decoder revisions revisit older captures.

## Keys and historical coverage

Model-17 legacy key recovery follows the shared updater-recovery path described
in [key material](key-material.md). A model number alone does not establish the
key for every encrypted section; the worker verifies the exact recipient.
Plaintext extraction continues when another section has no matching key.

A static alias is not a historical version index. A manifest reference or inferred
filename is a discovery lead, and an unavailable URL does not establish possession
of its contents. Current coverage comes from verified catalog receipts and the
worker's pending queues, not dated research totals. See the
[platform guide](archive-platform.md) for scheduling and retry behavior.
