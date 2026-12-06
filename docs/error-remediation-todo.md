# Archive error remediation checklist

Scope: all errors in committed archive ledgers, including partial/successful workflows. Preserve evidence and provenance; never relax signatures, checksums, or immutable publication identity. No commit or push without approval.

- [ ] **1. Google Play acquisition (3,449 failed selectors; fixes awaiting approval; source coverage still incomplete)**
  - [x] Classify saved failures: 2,516 requested/returned version mismatches and 933 anonymous-delivery rejections across 82 package/version pairs and multiple device profiles.
  - [x] Reverse compiled GPlayApi 4.0.0 AnonymousDeliveryApi, compare its request fields and status handling with the pinned Goopdl client. Evidence: Maven AAR SHA-256 eac39ddc9f5ccc85df40b1537a08be1f331694db9e401ba1f9c04c8cd6357b1b.
  - [x] Preserve distinct anonymous delivery status codes 2, 3, 7, 9 and unknown statuses in sanitized retry records. Add offline protocol and ledger tests.
  - [x] Maintain exact requested-version and APK signature checks; never relabel an offered current build as an older requested build.
  - [ ] Establish whether historical versions remain servable for any of the 82 requested package/version pairs, based on real Play protocol evidence. Anonymous live check-in is intentionally CI-only; no local bypass.
  - [ ] Recover genuinely available missing versions through verified deliveries; leave unavailable selections recorded and retryable.

- [ ] **2. Desktop installer acquisition (300 recorded errors; fixes awaiting approval; source coverage still incomplete)**
  - [x] Classify the 123 source 404s: 118 involve derived cross-platform leads, while the remainder have other native/index evidence. Do not fabricate availability.
  - [x] Trace 138 truncated/non-200 Common Crawl captures across 58 original URLs; verify one published WARC has WARC-Truncated: length. Keep incomplete captures excluded from full installer publication.
  - [x] Reverse historical Common Crawl ARC records: absence of a WARC-Payload-Digest is normal for ARC; compute SHA-1 on decoded content and compare with CDX, then enforce original HTTP Content-Length. Add full/partial/wrong-hash ARC tests.
  - [x] Trace all 15 historical Homebrew SHA-256 mismatches to a mutable Sonos download redirect. Nine exact expected hashes already exist in the archive (seven same-family and two unknown-family macOS artifacts); independently verify their published Release digests and sizes.
  - [x] Reconcile a historical checksum only to an exact remotely verified preserved asset, retaining Homebrew provenance as a metadata assertion rather than a claim that the mutable URL served those bytes. Add positive, negative and cooldown-independent tests.
  - [x] Verify the 10 original old WinGet Url/Sha256 manifests and parse each correctly with the earlier local fix.
  - [x] Inspect macOS disk-image binary structure: all six separately published 1 MiB-or-less assets match their preservation SHA-256 but lack the required UDIF koly trailer. A real 56 MiB Sonos disk image has the trailer. Reject such incomplete new captures before publication; add a regression test.
  - [x] Reverse the valid 56 MiB DMG's real Controller Info.plist: CFBundleShortVersionString and CFBundleVersion contain literal ?? placeholders. Preserve its proven bundle identity rather than incorrectly requiring numeric versions. Verified the corrected inspector directly against the original published DMG.
  - [ ] Find authentic alternate full versions for six not-yet-archived Homebrew hashes, 123 unavailable direct URLs, and incomplete Common Crawl captures; never accept wrong SHA or short installer bodies.
  - [ ] Preserve the six already-published truncated DMGs as historical partial captures, explicitly distinguish them from complete installers in authoritative metadata, and recover full images when possible.
  - [ ] Confirm the corrected metadata inspector reconciles the real 56 MiB preserved DMG in the next authorized archive run; retain any other genuine decoder gaps.

- [ ] **3. Mobile installer acquisition (50 recorded errors; investigated and locally fixed where supported; source coverage remains partial)**
  - [x] Reconcile errors by source identity: 50 error records concern 21 original URLs; 43 failures are attached to 16 URLs with independently preserved, verifier-accepted APKs. The remaining 7 failures concern 5 URLs without archived APKs.
  - [x] Categorize failure reasons: 23 truncated/non-200 Common Crawl records, 11 Wayback non-ZIP bodies, 10 refused connections, 5 HTTP 404s, 1 connection reset. These are distinct archive observations, not 50 missing versions.
  - [x] Reverse real Sonos APK structure and signer metadata with the repository's pinned APK verifier. All 48 published APK artifacts have valid signatures; 45 match primary configured package signer, one 12.0 app uses a separately configured Sonos signer, and two beta-package APKs are not in the primary signer configuration. Do not describe all 48 as sharing one signer.
  - [x] Verify Common Crawl WARC for the still-missing SonosAndroidController1305.apk: 2021-04-22 snapshot is exactly 1,048,576 bytes and carries WARC-Truncated: length, despite original HTTP 200. Other sampled captures share this truncated 1 MiB pattern.
  - [x] Inspect exact Wayback response headers, not just replay status: 1305 replay retained 1,048,576 bytes against original crawler length 97,181,982 bytes; 1206 and 72.2-39150 likewise expose oversized original crawler lengths. Implement early rejection of definitively truncated raw Wayback responses before payload downloads, retaining failed-capture provenance. Add unit and end-to-end mobile history tests.
  - [x] Identify the actual unpreserved URLs: production SonosAndroidController1305.apk, plus four URLs derived from Sonos's QAtest/FakeRelease1 stage manifest. Preserve these as distinct missing and non-production observations, never pretend a staging 404 is an absent release.
  - [x] Inspect historical APK 13.0.5 availability: a third-party APKMirror catalog lists a Google Play-distributed 13.0.5 build, but this does NOT establish byte-for-byte identity with the missing Sonos-hosted Fire OS APK. Do not relabel third-party bytes as official Sonos-hosted delivery.
  - [ ] Recover the complete authentic Sonos-hosted 1305 binary from an independently verified source, if any survives. The saved Wayback and Common Crawl captures hold only the same short fragment, and the live URL was 404 in the recorded ledger.
  - [ ] Examine whether the archive's legacy-labeled 12 signed com.sonos.acr2 APKs should be annotated as S2 product family without renaming existing verified release assets or changing historical provenance.

- [ ] **4. Historical Wayback/Common Crawl indexes (18,107 desktop + 1,226 mobile records on current committed ledgers; fixes awaiting CI validation)**
  - [x] Deduplicate by actual query identity: desktop has 738 distinct error endpoint URLs; 17,407 failed Common Crawl directory query states span 22,100 collection/root combinations. 15,833 of those report a closed upstream connection. Mobile's current count is 1,226 error records.
  - [x] Trace per-query spam: after HTTP 503 or repeated connection closures, the original worker continued issuing requests against the failing Common Crawl host. Source guidance confirms severe API rate limits and recommends pausing after 503.
  - [x] Use the existing persisted host cooldown for 403/429/503, explicit Retry-After, and connection failures; treat HTTP 400/502/504 as query-specific so narrower independent queries remain eligible and cursors are retained.
  - [x] Clear expired shared host failure history upon a successful source query. Test cooldown persistence and eventual resume, without reducing index coverage or changing completion receipts.
  - [x] Prove independent providers continue: a Common Crawl outage cannot disable Wayback, and a Wayback outage cannot disable Common Crawl. Cross-lane fixture tests pass.
  - [x] Replay offline against the actual 22,100-query desktop checkpoint: one simulated transport failure issued exactly one source request, retained all 22,100 query identities and all 4,693 previously completed query states.
  - [x] Remove speculative historical directory cross-products. Retain every directory that actually yielded an installer (including one-off finds), plus live/previously productive firmware manifest directories. Desktop Common Crawl query states fell 23,010 → 1,430; mobile 5,460 → 650 recorded states (up to 1,040 after all four evidenced directories are checked); firmware Wayback directories 960 → 15, with every recorded capture identity preserved.
  - [x] Stop refreshing already completed Common Crawl crawl snapshots every seven days. Discover newly published collections instead; retry incomplete queries independently.
  - [x] Rewrite desktop, mobile, and firmware discovery checkpoints offline, retaining verified captures and removing obsolete failed query states without source requests.
  - [ ] Investigate remaining HTTP 400 queries separately against the source API; distinguish malformed requests/page boundaries from a server-side invalid-response condition.
  - [ ] After deploying, inspect live query counts and cursor advancement; verify that the new crawl-release-only schedule preserves future discoveries.
- [ ] **5. Firmware discovery/acquisition (2,333 preservation items previously pending)** — Rebuild scoped frontier, retry legitimate sources, verify manifests/payloads and outstanding publication state. App Store crawl contamination was fixed locally.
- [ ] **6. GPL discovery and binary scanning**
  - [x] Prove most apparent failures are speculative negatives, not missing sources: 55,381 ordinary S3 `AccessDenied XML` responses after 55,421 numeric probes; 39 separately verified GPL indexes.
  - [x] Stop repeatedly requesting unsupported numerical guesses. Preserve the numeric exploration cursor and remove obsolete per-key XML-denial observations; retain verified indexes, evidenced URLs, and inconclusive responses.
  - [x] Remove redundant neighbor probing already covered by the continuing numeric frontier; refresh evidence-backed XML denials weekly rather than daily.
  - [x] Regenerate the GPL discovery report without implying retained candidate records equal total probes. Discovery JSON shrank from 22.8 MB to ~114 KB, keeping 39 verified indexes and all 1,367 fully stream-verified published source archives.
  - [x] Separate GPL binary scan cache revision from unrelated GPL acquisition/retry code, proving the old and new scan implementations agree using the original source files. Preserve all 3,467 completed scan checkpoints and 93 failed acquisitions without re-downloading binaries.
  - [x] Reconcile binary-scanning input coverage against the actual 3,288 unique preserved digests: 3,182 already scanned in the current source pool, 93 failed source acquisitions, and 13 newly discovered inputs. The independent binary worker has **106 genuinely outstanding inputs**, not the stale 2,289 shown previously; regenerate the report without claiming those 106 were successfully scanned.
  - [ ] Verify the numeric-cursor and binary scanner changes in live CI; investigate the 93 failed source acquisitions and 13 new inputs without falsely marking missing bytes as verified.
  - [ ] Differentiate truly absent newer releases from returned access challenges without relaxing content or signature verification.
- [ ] **7. Release audit (575 missing claims, 87 duplicates, 15 unexplained bundles earlier)** — Reconcile historical bundles and standalone records without deleting evidence; rerun current audit. The 15 orphan web bundles were verified, and local recovery logic was added.

Items #1–#4 and #6 have evidence-backed fixes. Remaining source gaps and unverified production behavior stay open. Commit only the reviewed discovery/index cleanup, and evaluate the remaining workstreams independently.