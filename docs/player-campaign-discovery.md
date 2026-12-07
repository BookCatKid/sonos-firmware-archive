# Public Sonos player campaign paths

There are at least two production path families on Sonos's public update hosts:
the legacy `/firmware/Prod/` campaign folders and
`/firmware/products/players/<platform>/prod/`. Do not infer a manifest's build
from the folder that served it. The manifest body gives the system and default
versions; each image gives its own build and package model.

## Reproduce from Sonos's sources

1. Fetch the ordinary anonymous S2 feed at
   [Sonos's public update endpoint](https://update.sonos.com/firmware/swgen/2/latest/update.upm?sonosid=Anonymous&householdid=nohhid&cmaj=81&cmin=0&cbld=52).
   Keep the exact body and HTTP Content-Location. In the December 7, 2026 UTC
   replay, the body SHA-256 was
   `5697de63074999fdc8c0b70208f1b6fa75d117e2fd7cdef705860731eafe818a`.
   Read the literal image and base URLs before deriving anything.
2. In the player path family, independently compute the first 16 hex characters
   of SHA-256 over the UTF-8 string `<build>-<release label>`, uppercase them,
   and compare with the token Sonos actually returned. The first-party body
   verified the rule for `86.12-83150 / RC-1` and `98.1-83231 / RC-2`.
   Use the exact label, including the hyphen. Do not assume this also works for
   a legacy token, a path containing a client train, or the Content-Location ID.
3. Start with a legacy production package URL already in our own first-party
   observations. Extract its actual build, release label, and package model.
   Only derive a player-package URL if we have a formula-matching platform
   witness for the **same major build family and model**. A default-base
   expansion is a witness only after a successful probe. Keep both the legacy
   URL and the platform witness on the candidate. The generator does not create
   Dev URLs or permute unsupported labels, platforms, or build numbers.
4. Check the resulting package on Sonos. A read of bytes 0–3 must return HTTP
   206 and an exact Content-Range with UPD magic `49 7f 16 35` before calling it
   a live package in a manual spot check. This is not full-file validation.
   The archive still downloads and hashes the complete response before
   publication. If a verified release asset already has the same bytes and
   package identity, keep that asset and record the additional source URL.

## Reproduced results

- The public manifest's `cep20` references for `86.12-83150` resolved for
  models **8, 9, 12, 13, 14, 17, 20 and 22**. Of the default `cep25`
  candidates for `98.1-83231`, **23** passed the size-range and magic check,
  including model 25. Ten returned 404. See [the model map](model-map.md);
  these are observed distribution paths, not authoritative platform names.
- Joining our own legacy `86.11-82170` observations to the first-party
  `cep20` witnesses recovered **eight** alternate URLs. Full SHA-256
  comparison confirmed all eight are the same bytes as the existing
  packages, not eight newly recovered binaries. Across the 56 bounded leads
  derived from the pinned catalog and the two witnessed platform cohorts,
  32 answered with a valid firmware prefix (24 returned 404). Full hashes
  matched existing packages for all 32: eight for `86.11-82170`, 23 for
  `98.0-82170`, and one for `98.0-83230`.
- An independently retained `86.8-78270` sibling `update.upm` served a
  `96.0-78270` manifest on both public hosts. Its package paths follow the
  body, not the requested folder. A separate `91.0-68261` production
  manifest served by both public hosts named a `/firmware/Dev/` base. Its
  model-25 production counterpart returned HTTP 200, 96,177,269 bytes. The
  crawler preserves the original edge and considers the production
  counterpart as a separate lead. This does not justify probing the reverse
  direction for payloads.
- The new SHA-256 recipe did **not** reproduce any of the 38 distinct legacy
  build/label/token tuples sampled from our own catalog. That is a negative
  test of this recipe, not proof of how Sonos generates older tokens.
- [Sonos's public release notes](https://support.sonos.com/en-us/article/release-notes-sonos-system-updates)
  list builds from 92.x through 95.x, including `93.1-74010`. This
  reproduction found no preserved model-25 package in that range in the
  pinned catalog and no matching URL in its saved public-index results.
  Eight index hosts were still pending, so coverage was explicitly
  incomplete. Release-note evidence is not a download location. Do not
  mark these builds unavailable everywhere or inherit old search counts.

## Original Move (model 25): bounded historical follow-up

Sonos's release-note footnotes say that `92.0-72090` and `92.0-72171` went
to a named subset including **Move 2**, not the original Move. Do not
count those as missing model-25 packages without contrary device-specific
evidence. The other nine release-note builds in the 92–95 range remain
possible leads, not verified releases for this model.

On December 7 UTC, we tried the two witnessed RC labels on the public
`cep25` path for six additional release-note builds: `92.0-70280`,
`92.0-71170`, `93.1-74010`, `94.1-75011`, `94.1-75140`, and
`95.1-78010`. All 12 candidate paths returned 404; the same range check
on the currently advertised model-25 package succeeded. This tests that
particular path family and labels only.

The Wayback availability query for the exact anonymous S2 feed returned a
September 10 capture for each requested date in the 92–95 window. That
preserved Sonos manifest is `97.1-80312` (SHA-256
`6cf36d095ef565d24e2591eec36bfebc7ed9b6ab206ecb37d1829b22c6191725`)
and contains no 92–95 package references. Four focused CDX prefix
requests returned 503, not a negative search result. Prioritize a
first-party manifest URL or update log dated to the release window
over further guesses at old campaign tokens.
