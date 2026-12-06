#!/usr/bin/env python3
"""Discover and preserve GPL sources from Sonos's original download server."""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
import time
import urllib.parse
from pathlib import Path

from sonos_firmware.deadline import winding_down
from sonos_firmware.gpl_binary_evidence import scan_binary
from sonos_firmware.gpl_archive import (
    HttpResult, artifact_checkpoint, atomic_json, candidates, capture_response, download_artifact,
    get_page, index_url, load_json, offline_candidates, pause,
    timestamp, valid_version, version_at, file_sha256, source_receipt_keys,
)

from sonos_firmware.retry import due, select

ROOT = Path(__file__).resolve().parents[2]
LIVE = ROOT / "data/gpl/live"


def live_catalog(output: Path) -> dict:
    catalog = load_json(output / "catalog.json", {"schema_version": 1, "releases": {}})
    if catalog.get("schema_version") != 1 or not isinstance(catalog.get("releases"), dict):
        raise ValueError("unsupported live GPL catalog format")
    return catalog


def index_key(snapshot, position):
    return 'gpl.html' if position == 0 else 'gpl-index--' + snapshot['sha256'][:16] + '.html'


def all_links(record):
    return record.get('observed_links', record['links'])


def save_index(version: str, response: HttpResult, output: Path) -> dict:
    catalog = live_catalog(output)
    prior = catalog['releases'].get(version)
    snapshots = list(prior.get('index_snapshots', [])) if prior else []
    if prior and not snapshots:
        original = output / 'indexes' / (version + '.html')
        if original.exists():
            if file_sha256(original) != prior['sha256']:
                raise ValueError('previous GPL index capture does not match its receipt')
            retained = output / 'indexes' / (version + '--' + prior['sha256'] + '.html')
            retained.write_bytes(original.read_bytes())
            snapshots.append({key: prior[key] for key in ('sha256', 'bytes', 'url', 'checked_at') if key in prior})
            snapshots[-1]['capture_file'] = str(retained.relative_to(output))
    record = capture_response(version, response, output)
    if record['state'] == 'verified':
        retained = output / 'indexes' / (version + '--' + record['sha256'] + '.html')
        retained.write_bytes(response.data)
        if record['sha256'] not in {row['sha256'] for row in snapshots}:
            snapshots.append({**{key: record[key] for key in ('sha256', 'bytes', 'url', 'checked_at')},
                              'capture_file': str(retained.relative_to(output))})
        record['index_snapshots'] = snapshots
        links = {(row['url'], row['filename']): row for row in all_links(prior)} if prior else {}
        links.update({(row['url'], row['filename']): row for row in record['links']})
        record['observed_links'] = list(links.values())
        catalog['releases'][version] = record
        catalog['updated'] = timestamp()
        atomic_json(output / 'catalog.json', catalog)
    return record


def discover(args: argparse.Namespace) -> int:
    output = args.output
    catalog = live_catalog(output)
    known = {k for k, v in catalog["releases"].items() if v["state"] == "verified"}
    evidence = offline_candidates(ROOT)
    sitemap_evidence = load_json(output / "site-evidence.json", {"version_evidence": {}})
    for version, sources in sitemap_evidence.get("version_evidence", {}).items():
        if valid_version(version) not in known:
            evidence.setdefault(version, set()).update(sources)
    binary_manifest = load_json(output / "binary-evidence.json", {"version_evidence": {}})
    for version, sources in binary_manifest.get("version_evidence", {}).items():
        if valid_version(version) not in known:
            evidence.setdefault(version, set()).update(sources)
    for binary in args.binary:
        report = scan_binary(binary)
        print(f"binary {report['filename']}: {report['entries_scanned']} decoded entries; "
              f"complete={report['complete']}; GPL versions={list(report['version_evidence'])}", flush=True)
        for version, locations in report["version_evidence"].items():
            for location in locations:
                evidence.setdefault(version, set()).add(
                    f"binary:{report['filename']}:{location.get('entry') or '<raw>'}:"
                    f"{location['offset']}:{location['format']}")
    state = load_json(output / "discovery.json", {"schema_version": 1, "candidates": {}})
    # The ordinal cursor records completed numeric exploration. The tens of
    # thousands of ordinary S3 AccessDenied XML responses are not distinct
    # archival assets and need neither duplicate receipts nor repeated probes.
    def speculative_denial(row):
        return (row.get('state') == 'access-denied' and
                row.get('reason') == 'AccessDenied XML' and not row.get('evidence'))
    tracked = ('version', 'url', 'state', 'reason', 'http_status', 'checked_at',
               'next_attempt_at', 'consecutive_failures', 'priority', 'evidence')
    checked = {version: {key: row[key] for key in tracked if key in row}
               for version, row in state['candidates'].items() if not speculative_denial(row)}
    state['candidates'] = checked
    # Saved verified indexes are observations to refresh, not a release list
    # required before discovery. New versions still come from evidence/grammar.
    for version in sorted(known):
        checked.setdefault(version, {key: catalog['releases'][version][key]
                                     for key in tracked if key in catalog['releases'][version]})
    pending = {version: item for version, item in state.get('pending_versions', {}).items()
               if item.get('evidence')}
    for item in candidates(known, evidence=evidence):
        version = item['version']
        if version not in checked:
            prior = pending.get(version, {})
            pending[version] = {**item, 'priority': min(prior.get('priority', item['priority']), item['priority']),
                                'evidence': sorted(set(prior.get('evidence', [])) | set(item['evidence']))}
    pending = {version: item for version, item in pending.items() if version not in checked}
    exploration = state.get('exploration', {})
    cursor = exploration.get('next_ordinal', 0)
    version_at(cursor)  # Validate the saved ordinal before any network request.
    backoff = dict(state.get('source_backoff', {}))
    paused = bool(backoff) and not due(backoff)
    next_saved = exploration.get('next_saved', True)
    total = 0
    errors = [{'state': 'source-cooldown', 'reason': backoff.get('reason'),
               'http_status': backoff.get('http_status')}] if paused else []

    def save():
        nonlocal cursor
        while version_at(cursor) in checked or version_at(cursor) in pending:
            cursor += 1
        state.update(updated=timestamp(), status='partial' if errors or pending else 'ok', errors=errors,
                     checked_this_run=total, pending_versions=pending, pending_version_total=len(pending),
                     source_backoff=backoff,
                     exploration={'policy': 'continuing-numeric-frontier', 'next_ordinal': cursor,
                                  'next_saved': next_saved})
        atomic_json(output/'discovery.json', state)

    save()
    backlog = list(pending.values())
    retries = [{'version': version, 'priority': row.get('priority', -1),
                'evidence': row.get('evidence', [index_url(version)])} for version, row in checked.items()]
    todo = [] if paused else select(backlog + retries, checked,
                                   key=lambda item: item['version'], force=args.recheck)

    def frontier():
        ordinal = cursor
        while not winding_down():
            version = version_at(ordinal)
            ordinal += 1
            if version not in checked and version not in pending:
                yield {'version': version, 'priority': 2, 'evidence': [], 'ordinal': ordinal - 1}

    pending_items = iter(todo)

    def work():
        nonlocal next_saved
        speculative = frontier()
        while not winding_down():
            saved = next_saved
            try:
                item = next(pending_items) if saved else next(speculative)
            except StopIteration:
                item = next(speculative)
                saved = False
            next_saved = not saved
            yield item

    for item in (() if paused else work()):
        if winding_down():
            break
        version = item["version"]
        try:
            response = get_page(index_url(version))
            record = save_index(version, response, output)
        except (OSError, ValueError) as error:
            record = {"version": version, "url": index_url(version), "checked_at": timestamp(),
                      "state": "network-error", "reason": str(error)}
        record.update(artifact_checkpoint(record, checked.get(version), success_hours=168,
                                          negative=(record['state'] == 'access-denied' and
                                                    record.get('reason') == 'AccessDenied XML')))
        if record['state'] not in {'verified', 'not-served', 'access-denied'} or (
            record['state'] == 'access-denied' and record.get('reason') != 'AccessDenied XML'
        ):
            errors.append({'version': version, 'state': record['state'], 'reason': record.get('reason')})
        record["priority"] = item["priority"]
        record["evidence"] = item["evidence"]
        checked[version] = {key: record[key] for key in tracked if key in record}
        pending.pop(version, None)
        if speculative_denial(record) and 'ordinal' in item:
            cursor = max(cursor, item['ordinal'] + 1)
            checked.pop(version)
        total += 1
        print(f"{total}: {version} {record['state']} HTTP {record.get('http_status', 'n/a')}", flush=True)
        if record["state"] == "verified":
            print(f"NEW verified GPL release: {version} ({len(record['links'])} links)", flush=True)
        # An object-store AccessDenied response can indicate an absent key; don't
        # interpret it as positive absence or an Akamai ban. Stop on challenges.
        if record["state"] in {"rate-limited", "network-error"} or record.get('http_status') in {500, 502, 503, 504} or (
            record["state"] == "access-denied" and record.get("reason") != "AccessDenied XML"
        ):
            backoff = {**artifact_checkpoint(record, backoff), 'reason': record.get('reason'),
                       'http_status': record.get('http_status')}
            save()
            print("stopping sweep on access challenge or network failure", flush=True)
            break
        backoff = {}
        save()
        pause(args.delay)
    save()
    print(f"checked_this_run={total} verified_total={len([r for r in live_catalog(output)['releases'].values() if r['state']=='verified'])}")
    return 0


def indexes(args: argparse.Namespace) -> int:
    output = args.output
    versions = set(args.version)
    if args.all_known:
        versions |= {v for v, x in live_catalog(output)["releases"].items() if x["state"] == "verified"}
    if not versions:
        if args.all_known:
            print('No observed GPL indexes to refresh; discovery starts independently.')
            return 0
        raise ValueError("specify --version or --all-known")
    source = args.cache_dir
    for i, version in enumerate(sorted(versions, key=lambda s: tuple(map(int, s.split('.'))))):
        if winding_down():
            break
        valid_version(version)
        if source:
            path = source / f"{version}.html"
            if not path.exists():
                raise FileNotFoundError(f"missing directly captured Sonos index: {path}")
            response = HttpResult(200, path.read_bytes(), "text/html", index_url(version))
        else:
            response = get_page(index_url(version))
        record = save_index(version, response, output)
        print(f"{version}: {record['state']} ({len(record.get('links', []))} links)", flush=True)
        if not source and i + 1 < len(versions):
            pause(args.delay)
    return 0


def run_gh(*args: str, capture: bool = True) -> str:
    result = subprocess.run(["gh", *args], check=True, text=True,
                            stdout=subprocess.PIPE if capture else None, stderr=subprocess.PIPE if capture else None)
    return result.stdout if capture else ""


def publish(item: dict, blob: Path, repo: str) -> dict:
    """Upload without overwriting a preexisting (possibly Wayback) asset."""
    version = item["version"]
    tag = f"gpl-{version}"
    try:
        release = json.loads(run_gh("api", f"repos/{repo}/releases/tags/{tag}"))
    except subprocess.CalledProcessError as error:
        if "404" not in error.stderr and "Not Found" not in error.stderr:
            raise
        run_gh("release", "create", tag, "-R", repo, "--title", f"Sonos GPL/LGPL {version}",
               "--notes", "Sources downloaded directly from Sonos or their linked upstream distributors. Original licenses apply.")
        release = json.loads(run_gh("api", f"repos/{repo}/releases/tags/{tag}"))
    name = item["filename"]
    existing = next((asset for asset in release.get("assets", []) if asset["name"] == name), None)
    original_conflict = False
    if existing:
        remote_hash = (existing.get("digest") or "").removeprefix("sha256:")
        if existing["size"] != item["bytes"] or remote_hash != item["sha256"]:
            original_conflict = True
            name = f"direct-{item['sha256'][:12]}-{item['filename']}"
            existing = next((asset for asset in release.get("assets", []) if asset["name"] == name), None)
    if existing:
        remote_hash = (existing.get("digest") or "").removeprefix("sha256:")
        if existing["size"] != item["bytes"] or remote_hash != item["sha256"]:
            raise RuntimeError(f"existing asset digest conflict: {tag}/{name}")
        return {"state": "published", "release_url": existing["browser_download_url"],
                "release_asset": name, "original_name_conflict": original_conflict, "verified_existing": True}
    with tempfile.TemporaryDirectory(dir=blob.parent) as directory:
        link = Path(directory) / name
        os.link(blob, link)
        run_gh("release", "upload", tag, str(link), "-R", repo)
    updated = json.loads(run_gh("api", f"repos/{repo}/releases/tags/{tag}"))
    observed = next((a for a in updated["assets"] if a["name"] == name), None)
    if not observed or observed.get("size") != item["bytes"] or (observed.get("digest") or "").removeprefix("sha256:") != item["sha256"]:
        raise RuntimeError(f"GitHub reported mismatched upload for {tag}/{name}")
    return {"state": "published", "release_url": observed["browser_download_url"],
            "release_asset": name, "original_name_conflict": original_conflict, "verified_existing": False}


def archive(args: argparse.Namespace) -> int:
    catalog = live_catalog(args.output)
    records = load_json(args.output / "artifacts.json", {"schema_version": 1, "artifacts": {}})
    count = 0
    total_bytes = 0
    validated_blobs = {}
    def local_blob(item):
        digest = item.get('sha256')
        if not digest:
            return None
        if digest not in validated_blobs:
            blob = args.store / 'sha256' / digest[:2] / digest
            validated_blobs[digest] = blob if blob.is_file() and file_sha256(blob) == digest else None
        return validated_blobs[digest]
    def incomplete(item: dict | None) -> bool:
        if not item:
            return True
        if item.get("published"):
            return False
        if item.get('state') == 'verified':
            return args.publish or local_blob(item) is None
        # Failures expire automatically; successful immutable content stays put.
        return args.retry_errors or due(item)
    versions = list(args.version)
    if args.next:
        if versions:
            raise ValueError("--next cannot be combined with --version")
        for candidate, entry in sorted(catalog["releases"].items(), key=lambda pair: tuple(map(int, pair[0].split('.')))):
            if entry["state"] != "verified":
                continue
            prior = records["artifacts"].get(candidate, {})
            keys = source_receipt_keys(all_links(entry), prior)
            pending = [link for link in all_links(entry) if
                       link["kind"] in ("source", "attribution") and
                       (link["origin"] == "sonos" or args.include_upstream) and
                       incomplete(prior.get(keys[link['url']]))]
            pending_indexes = args.publish and any(
                not prior.get(index_key(snapshot, position), {}).get('published') or
                prior[index_key(snapshot, position)].get('sha256') != snapshot.get('sha256')
                for position, snapshot in enumerate(entry.get('index_snapshots', [entry])))
            if pending or pending_indexes:
                versions.append(candidate)
                print(f"queued_incomplete_release={candidate} remaining={len(pending)}", flush=True)
    if not versions:
        print("No due GPL downloads in the chosen scope; failed sources remain scheduled for retry.")
        return 0
    work = []
    observations = {}
    for version in versions:
        entry = catalog['releases'].get(version)
        if not entry or entry['state'] != 'verified':
            raise ValueError(f'no verified direct-Sonos index for {version}')
        prior = records['artifacts'].get(version, {})
        keys = source_receipt_keys(all_links(entry), prior)
        for link in all_links(entry):
            if (args.filename and link['filename'] not in args.filename or
                link['origin'] != 'sonos' and not args.include_upstream or
                link['kind'] not in ('source', 'attribution') or not incomplete(prior.get(keys[link['url']]))):
                continue
            work.append({'version': version, 'link': link})
            previous = prior.get(keys[link['url']])
            if previous and previous.get('state') != 'verified':
                observations[(version, link['url'])] = previous
    chosen = select(work, observations, key=lambda item: (item['version'], item['link']['url']), force=args.retry_errors)
    selected = {(item['version'], item['link']['url']) for item in chosen}
    throttled_hosts = set()
    storage_exhausted = False
    for version in versions:
        if winding_down():
            break
        valid_version(version)
        record = catalog["releases"].get(version)
        if not record or record["state"] != "verified":
            raise ValueError(f"no verified direct-Sonos index for {version}")
        version_assets = records["artifacts"].setdefault(version, {})
        keys = source_receipt_keys(all_links(record), version_assets)
        if args.publish:
            for position, snapshot in enumerate(record.get('index_snapshots', [record])):
                name = index_key(snapshot, position)
                if version_assets.get(name, {}).get('published') and version_assets[name].get('sha256') == snapshot['sha256']:
                    continue
                index_path = args.output / snapshot.get('capture_file', f'indexes/{version}.html')
                if file_sha256(index_path) != snapshot['sha256']:
                    raise ValueError(f'index checksum changed for {version}')
                index_meta = {'state': 'verified', 'filename': name, 'sha256': snapshot['sha256'],
                              'bytes': index_path.stat().st_size, 'release_tag': f'gpl-{version}', 'release_asset': name}
                receipt = publish({**index_meta, 'version': version}, index_path, args.repo)
                index_meta.update(receipt)
                index_meta['published'] = True
                version_assets[name] = index_meta
                atomic_json(args.output / 'artifacts.json', records)
        for link in all_links(record):
            if winding_down():
                break
            if (version, link['url']) not in selected:
                continue
            if args.filename and link["filename"] not in args.filename:
                continue
            if link["origin"] != "sonos" and not args.include_upstream:
                continue
            if link["kind"] not in ("source", "attribution"):
                continue
            receipt_key = keys[link['url']]
            old = version_assets.get(receipt_key)
            if not incomplete(old):
                continue
            if old and old.get("state") in {"verified", "published"}:
                blob = local_blob(old)
                if blob:
                    if args.publish:
                        receipt = publish({**old, "version": version}, blob, args.repo)
                        old.update(receipt)
                        old["published"] = True
                        atomic_json(args.output / "artifacts.json", records)
                    continue
                # Ephemeral runner: recover missing local blobs from Sonos, not a
                # stale receipt left by a previously interrupted publication.
            host = urllib.parse.urlsplit(link.get('fetch_url') or link['url']).hostname
            if host in throttled_hosts or storage_exhausted:
                continue
            for attempt in range(3):
                try:
                    result = download_artifact(link, args.store)
                except (OSError, TimeoutError) as error:
                    result = {"state": "network-error", "filename": link["filename"], "error": str(error)}
                if result["state"] not in {"network-error", "incomplete-transfer"} and not (
                    result["state"] == "http-error" and result.get("http_status") in {500, 502, 503, 504}
                ):
                    break
                if attempt < 2:
                    time.sleep(2 ** (attempt + 1))
            if result["state"] == "verified":
                result["release_tag"] = f"gpl-{version}"
                total_bytes += result["bytes"]
                if args.publish:
                    receipt = publish({**result, "version": version}, args.store / "sha256" / result["sha256"][:2] / result["sha256"], args.repo)
                    result["publish_state"] = receipt["state"]
                    result["published"] = receipt["state"] == "published"
                    if receipt["state"] == "published":
                        result["release_url"] = receipt["release_url"]
                        result["release_asset"] = receipt["release_asset"]
                        result["original_name_conflict"] = receipt["original_name_conflict"]
                        result["state"] = "published"
                    else:
                        result["publish_conflict"] = receipt
            result.update(source_url=link['url'], fetch_url=link.get('fetch_url'), origin=link['origin'], kind=link['kind'])
            result.update(artifact_checkpoint(result, old))
            version_assets[receipt_key] = result
            records["updated"] = timestamp()
            atomic_json(args.output / "artifacts.json", records)
            count += 1
            print(f"{version}/{link['filename']}: {result['state']} bytes={result.get('bytes', 0)}", flush=True)
            if result["state"] == "http-error" and result.get("http_status") == 429:
                throttled_hosts.add(host)
                print(f"{host}: rate limited; continuing other sources", flush=True)
            if result["state"] == "insufficient-space":
                storage_exhausted = True
                print("storage exhausted; continuing already cached work", flush=True)
            pause(args.delay)
    print(f"attempted={count} verified_bytes={total_bytes}")
    return 0


def report(args: argparse.Namespace) -> int:
    catalog = live_catalog(args.output)
    receipts = load_json(args.output / "artifacts.json", {"artifacts": {}})["artifacts"]
    discovery_state = load_json(args.output / "discovery.json", {"candidates": {}})
    discovery = discovery_state["candidates"]
    site = load_json(args.output / "site-evidence.json", {"sitemaps": {}, "version_evidence": {}, "related_pages": []})
    binary = load_json(args.output / "binary-evidence.json", {"scans": {}, "version_evidence": {}})
    scanned_inputs = dict(binary.get('scans', {}))
    for identity, observation in binary.get('repositories', {}).get(binary.get('repository'), {}).items():
        if observation.get('status') in {'scanned', 'partial'}:
            scanned_inputs[identity] = {'complete': observation['status'] == 'scanned',
                                        'bytes_scanned': observation.get('bytes_scanned', 0)}
    versions = {v: r for v, r in catalog["releases"].items() if r["state"] == "verified"}
    source = sum(sum(link["origin"] == "sonos" for link in all_links(r)) for r in versions.values())
    upstream = sum(sum(link["origin"] == "upstream" for link in all_links(r)) for r in versions.values())
    archived = sum(sum(r.get("state") in {"verified", "published"} for r in ver.values()) for ver in receipts.values())
    published = sum(sum(r.get("published", False) for r in ver.values()) for ver in receipts.values())
    release_coverage = {}
    for version, record in sorted(versions.items(), key=lambda pair: tuple(map(int, pair[0].split('.')))):
        data = receipts.get(version, {})
        keys = source_receipt_keys(all_links(record), data)
        expected = set(keys.values())
        expected.update(index_key(snapshot, position) for position, snapshot in
                        enumerate(record.get('index_snapshots', [record])))
        index_digests = {index_key(snapshot, position): snapshot.get('sha256')
                         for position, snapshot in enumerate(record.get('index_snapshots', [record]))}
        published_expected = {name for name in expected if data.get(name, {}).get('published') and
                              (not index_digests.get(name) or data[name].get('sha256') == index_digests[name])}
        source_names = {keys[link.get('url') or link['fetch_url']] for link in all_links(record) if link["kind"] == "source"}
        source_published = source_names & published_expected
        fully_checked = {name for name in source_published if
                         data[name].get("stream_integrity", {}).get("state") == "verified" and
                         data[name].get("stream_integrity", {}).get("expected_sha256") == data[name].get("sha256")}
        integrity_problems = {name for name in source_published if
                              data[name].get("stream_integrity", {}).get("state") in
                              {"content-mismatch", "invalid-source", "invalid-artifact", "http-error", "network-error"}}
        release_coverage[version] = {
            "expected_assets": len(expected), "published_assets": len(published_expected),
            "remaining_assets": len(expected - published_expected),
            "complete_publication": len(expected) == len(published_expected),
            "published_source_archives": len(source_published),
            "full_compressed_stream_verified": len(fully_checked),
            "stream_integrity_problems": len(integrity_problems),
        }
    published_sources = sum(v["published_source_archives"] for v in release_coverage.values())
    verified_sources = sum(v["full_compressed_stream_verified"] for v in release_coverage.values())
    summary = {"schema_version": 1, "generated": timestamp(), "source": "direct-sonos",
               "verified_index_versions": sorted(versions, key=lambda s: tuple(map(int, s.split('.')))),
               "verified_index_total": len(versions), "sonos_download_links": source,
               "external_upstream_links": upstream, "verified_downloads": archived,
               "published_downloads": published,
               "fully_published_releases": sum(entry["complete_publication"] for entry in release_coverage.values()),
               "published_source_archives": published_sources,
               "full_compressed_stream_verified_source_archives": verified_sources,
               "published_source_archives_awaiting_full_stream_verification": published_sources - verified_sources,
               "release_coverage": release_coverage,
               "retained_candidate_records": len(discovery),
               "numeric_frontier_next_ordinal": discovery_state.get("exploration", {}).get("next_ordinal", 0),
               "site_sitemaps_checked": len(site["sitemaps"]),
               "site_sitemaps_valid_xml": sum(item.get("state") == "verified-xml" for item in site["sitemaps"].values()),
               "site_linked_gpl_versions": sorted(site["version_evidence"], key=lambda s: tuple(map(int, s.split(".")))),
               "site_related_pages": len(site.get("related_pages", [])),
               "binary_scanned_inputs": len(scanned_inputs),
               "binary_executable_text_bytes_scanned": sum(scan.get("bytes_scanned", 0) for scan in scanned_inputs.values()),
               "binary_incomplete_scans": sum(not scan.get("complete", False) for scan in scanned_inputs.values()),
               "binary_pending_inputs": binary.get('pending_total', 0),
               "binary_scan_errors": len(binary.get('errors', [])),
               "binary_linked_gpl_versions": sorted(binary.get("version_evidence", {}), key=lambda s: tuple(map(int, s.split(".")))),
               "candidate_states": {s: sum(r["state"] == s for r in discovery.values()) for s in sorted({r["state"] for r in discovery.values()})},
               "completeness_proven": False,
               "limitations": ["The version grammar is unbounded in principle; unsuccessful probes do not prove a release never existed.",
                               "HTTP 403 is not treated as proof of absence.",
                               "Source archive validity does not prove exact correspondence with every distributed firmware binary."]}
    atomic_json(args.output / "report.json", summary)
    print(json.dumps(summary, indent=2))
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=LIVE)
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("indexes", help="Fetch and validate directly hosted index pages")
    p.add_argument("--version", action="append", default=[])
    p.add_argument("--all-known", action="store_true")
    p.add_argument("--cache-dir", type=Path, help="Use previously captured direct-Sonos HTTP 200 bodies")
    p.add_argument("--delay", type=float, default=2.5)
    p.set_defaults(func=indexes)
    p = sub.add_parser("discover", help="Resume prioritized version grammar sweep")
    p.add_argument("--delay", type=float, default=2.5)
    p.add_argument("--binary", type=Path, action="append", default=[])
    p.add_argument("--recheck", action="store_true")
    p.set_defaults(func=discover)
    p = sub.add_parser("archive", help="Verify sources and optionally publish to GitHub Releases")
    p.add_argument("--version", action="append", default=[])
    p.add_argument("--next", action="store_true", help="Resume unpublished sources and index snapshots across observed releases")
    p.add_argument("--include-upstream", action="store_true", help="Also preserve allowlisted upstream sources linked by observed indexes")
    p.add_argument("--retry-errors", action="store_true", help="Retry recorded failures immediately instead of waiting for backoff")
    p.add_argument("--filename", action="append", default=[], help="Only archive these exact source filenames")
    p.add_argument("--store", type=Path, default=ROOT / "artifacts/gpl-direct")
    p.add_argument("--delay", type=float, default=2.5)
    p.add_argument("--publish", action="store_true")
    p.add_argument("--repo", default="BookCatKid/sonos-firmware-archive")
    p.set_defaults(func=archive)
    p = sub.add_parser("report", help="Summarize direct host coverage without overstating completeness")
    p.set_defaults(func=report)
    args = parser.parse_args()
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
