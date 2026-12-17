#!/usr/bin/env python3
"""Discover Sonos firmware from public protocol roots and our saved frontier."""
import argparse
import json
import sys
import subprocess
import hashlib
import urllib.error
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'src'))
from sonos_firmware.discovery import write_json
from sonos_firmware.frontier_checkpoint import read_frontier, write_frontier
from sonos_firmware import releases
from sonos_firmware.frontier import discover, monitor_report, observed_artifacts
from sonos_firmware.archive_index import discover_archives as discover_sources
from sonos_firmware.firmware_archive import (
    acquisition_state, archive_candidates, capture_due, document_name, document_publication, register_document,
)
from sonos_firmware.retry import RequestBackoff
from sonos_firmware.releases import verified_asset
from sonos_firmware.release_series import ReleaseSeries
from sonos_firmware.metadata_sweep import discover_version_hints, discover_client_reports
from sonos_firmware.forum_archive import discover_forum_archive
from sonos_firmware.historical_firmware import replay_preserved_manifests


def installer_owned_urls(root, repository):
    # The installer workers retain live observations and refresh them independently.
    # Leave historical captures and outstanding firmware publications with their owner.
    owned = set()
    for kind, extensions in (("desktop", (".exe", ".dmg")), ("mobile", (".apk",))):
        path = root / f"data/apps/{kind}-archive.json"
        if path.exists():
            rows = json.loads(path.read_text()).get("source_observations", {}).get(repository, {})
            owned.update(url for url, row in rows.items()
                         if row.get("candidate", {}).get("url") == url
                         and not row["candidate"].get("archive_capture")
                         and urlsplit(url).path.lower().endswith(extensions))
    ledger = acquisition_state(root)
    owned.difference_update(row["candidate"]["url"] for row in ledger.get("sources", {}).get(repository, {}).values()
                            if row.get("status") != "preserved" or row.get("pending_publication"))
    return owned


def live_acquisition(root, repository, work, catalog_path):
    """Hand a fresh availability observation to the normal acquisition path."""
    ledger = acquisition_state(root)
    if (any(row.get('pending_publication') for row in ledger.get('sources', {}).get(repository, {}).values())
            or any(row.get('repository') == repository for row in ledger.get('unpublished_captures', []))):
        archive_candidates(root, repository, [], work, catalog_path=catalog_path)
        ledger = acquisition_state(root)

    def acquire(candidate, paused_hosts):
        nonlocal ledger
        observations = ledger.get('sources', {}).get(repository, {})
        if capture_due(candidate, observations.get(candidate.get('acquisition_id') or candidate['url'])):
            archive_candidates(root, repository, [candidate], work,
                               catalog_path=catalog_path, paused_hosts=paused_hosts, reconcile_pending=False)
            ledger = acquisition_state(root)
        backoff = RequestBackoff(ledger, repository)
        return {scope for scope in backoff.records if scope != 'publication' and backoff.paused(scope)}

    return acquire


def preserve(result, catalog_path, state_path, evidence, work, repository):
    if catalog_path.exists():
        catalog = json.loads(catalog_path.read_text())
    else:
        # The worker creates bookkeeping; adding a target needs no prior run.
        catalog = {'schema_version': 1, 'generated': datetime.now(timezone.utc).date().isoformat(),
                   'source_manifests': [], 'packages': [], 'raw_images': []}
        write_json(catalog_path, catalog)
    errors = []
    # Capture live sources before reconciling a potentially large document
    # archive: a mutable endpoint may change while metadata uploads are pending.
    archive_root = catalog_path.parent.parent if catalog_path.parent.name == 'data' else catalog_path.parent
    report = monitor_report(result, catalog, acquisition_state(archive_root), repository)
    candidates = report['available_uncatalogued_candidates'] + report['available_refresh_candidates']
    archived = archive_candidates(archive_root, repository, candidates, work,
                                  catalog_path=catalog_path, paused_hosts=result.get('blocked_hosts', ()))
    errors.extend(archived['errors'])
    catalog = json.loads(catalog_path.read_text())
    tag = 'manifest-snapshots-' + datetime.now(timezone.utc).date().isoformat()
    series = ReleaseSeries(repository, tag, 'Sonos discovery snapshots',
                           'Directly discovered public Sonos update manifests and download pages.')
    inventories = {}
    for manifest in [*result['manifests'], *result.get('documents', [])]:
        known = next((m for m in [*catalog.get('source_manifests', []), *catalog.get('source_documents', [])]
                      if m.get('sha256') == manifest['sha256'] and m.get('source_url') == manifest['url']), None)
        try:
            proof = document_publication(known, repository) if known else None
            if proof and proof['release_tag'] not in inventories:
                try:
                    inventories[proof['release_tag']] = releases.remote_assets(repository, proof['release_tag'])
                except urllib.error.HTTPError as error:
                    inventories[proof['release_tag']] = {} if error.code == 404 else error
                    error.close()
                except (OSError, subprocess.SubprocessError) as error:
                    inventories[proof['release_tag']] = error
            if proof and isinstance(inventories[proof['release_tag']], Exception):
                raise inventories[proof['release_tag']]
            if proof and verified_asset(repository, proof['release_tag'], proof['release_asset'],
                                        manifest['bytes'], manifest['sha256'], inventory=inventories[proof['release_tag']]):
                register_document(catalog_path, manifest, proof)
                catalog = json.loads(catalog_path.read_text())
                continue
            # Cached observations move between workers; their old absolute
            # temporary paths are not acquisition prerequisites.
            path = (evidence / Path(manifest['snapshot']).name).resolve()
            if not path.is_relative_to(evidence.resolve()):
                raise ValueError('manifest capture not in the discovery evidence directory')
            data = path.read_bytes()
            if len(data) != manifest['bytes'] or hashlib.sha256(data).hexdigest() != manifest['sha256']:
                raise ValueError('manifest capture hash mismatch')
            asset = work / document_name(manifest)
            asset.write_bytes(data)
            proof = series.publish(asset, manifest)
            # Extend a previously complete inventory without enumerating a
            # thousand old assets again after each new document upload.
            if isinstance(inventories.get(proof['release_tag']), dict):
                inventories[proof['release_tag']][asset.name] = {
                    'size': proof['bytes'], 'digest': 'sha256:'+proof['sha256'],
                    'browser_download_url': proof['release_url']}
            elif isinstance(inventories.get(proof['release_tag']), Exception):
                inventories.pop(proof['release_tag'])
            register_document(catalog_path, manifest, proof)
            catalog = json.loads(catalog_path.read_text())
        except (OSError, subprocess.SubprocessError) as error:
            errors.append({'source': manifest['url'], 'error': str(error)})
    errors.extend(series.errors)
    result['preservation_pending'] = archived['pending']
    result['preservation_errors'] = errors
    write_frontier(state_path, result)
    return bool(errors)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--state', type=Path, default=ROOT / 'data/discovery/firmware-frontier.json')
    parser.add_argument('--evidence-dir', type=Path, required=True)
    parser.add_argument('--report', type=Path, required=True)
    parser.add_argument('--catalog', type=Path, default=ROOT / 'data/catalog.json')
    parser.add_argument('--cold-start', action='store_true', help='ignore all saved frontier and catalog knowledge during discovery')
    parser.add_argument('--no-release-notes', action='store_true', help='disable public version hints for profile exploration')
    parser.add_argument('--publish', action='store_true')
    parser.add_argument('--artifact-root', type=json.loads, action='append', default=[],
                        help='protocol artifact root JSON with url and package_model; version is read from captured bytes')
    parser.add_argument('--repository', default='BookCatKid/sonos-firmware-archive')
    parser.add_argument('--work-dir', type=Path)
    parser.add_argument('--no-history-index', action='store_true', help='restrict discovery to live Sonos protocol roots and saved observations')
    args = parser.parse_args()
    old = read_frontier(args.state) if not args.cold_start else {}
    client_reports = None
    forum_archive = None
    if args.publish:
        client_reports = discover_client_reports(old.get('public_client_reports', {}))
        old['public_client_reports'] = client_reports
        pending = old.setdefault('pending_manifest_urls', [])
        pending.extend(url for url in client_reports['roots'] if url not in pending)
        forum_archive = discover_forum_archive(old.get('forum_archive', {}))
        old['forum_archive'] = forum_archive
        pending.extend(url for url in forum_archive.get('roots', {}) if url not in pending)
    hints = old.get('release_notes', {})
    if not args.no_release_notes:
        hints = discover_version_hints(hints)
    catalog = json.loads(args.catalog.read_text()) if args.catalog.exists() else {}
    archive_root = args.catalog.parent.parent if args.catalog.parent.name == 'data' else args.catalog.parent
    work = args.work_dir or args.evidence_dir.parent / 'publish'
    replay = None
    if args.publish and not args.cold_start:
        args.evidence_dir.mkdir(parents=True, exist_ok=True)
        replay = replay_preserved_manifests(archive_root, args.evidence_dir, args.repository, old)
    known = []
    cross_source = {'candidates': [], 'installer_pivots': [], 'errors': []}
    if not args.cold_start:
        cross_source = observed_artifacts(archive_root)
        known.extend(cross_source['candidates'])
        for package in catalog.get('packages', []):
            for url in dict.fromkeys([package.get('source_url'), *package.get('source_urls', [])]):
                if url and urlsplit(url).path.endswith(('.upd', '.exe', '.dmg', '.bin')):
                    url = 'https://' + url[7:] if url.startswith('http://') else url
                    known.append({'version': package['version'], 'package_model': package.get('package_model'),
                        'url': url, 'filename': urlsplit(url).path.rsplit('/', 1)[-1], 'source': 'saved-archive-observation',
                        'advertised_by': package.get('advertised_sources', {}).get(url)})
    if forum_archive:
        # Installer leads belong to the app targets; the firmware worker keeps
        # them in the shared candidate state without probing or acquiring them.
        known.extend({'version': 'unknown', 'package_model': None, 'url': url,
                      'filename': urlsplit(url).path.rsplit('/', 1)[-1], 'source': 'forum-archive'}
                     for url in forum_archive.get('installers', {}))
    result = discover(old, args.evidence_dir,
                      index_fetch=None if args.no_history_index else discover_sources, artifact_roots=args.artifact_root,
                      known_artifacts=known, version_hints=() if args.no_release_notes else hints.get('versions', []),
                      installer_pivots=cross_source['installer_pivots'],
                      installer_urls=installer_owned_urls(archive_root, args.repository) if not args.cold_start else (),
                      on_available=live_acquisition(archive_root, args.repository, work, args.catalog)
                      if args.publish else None)
    result['release_notes'] = hints
    if client_reports is not None:
        result['public_client_reports'] = client_reports
        if client_reports['status'] == 'partial':
            result['status'] = 'partial'
    if forum_archive is not None:
        result['forum_archive'] = forum_archive
        if forum_archive.get('status') in ('partial', 'failed'):
            result['status'] = 'partial'
    if cross_source['errors']:
        result['bootstrap_errors'].extend(cross_source['errors'])
        result['status'] = 'partial'
    if replay is not None:
        result['manifest_replay'] = old['manifest_replay']
        result['saved_manifest_replay'] = replay
        if replay['pending'] or replay['errors']:
            result['status'] = 'partial'
    if not args.no_release_notes and hints.get('status') == 'failed':
        result['status'] = 'partial'
    write_frontier(args.state, result)
    write_json(args.report, monitor_report(result, catalog))
    failed = False
    if args.publish:
        work.mkdir(parents=True, exist_ok=True)
        failed = preserve(result, args.catalog, args.state, args.evidence_dir, work, args.repository)
        catalog = json.loads(args.catalog.read_text())
        write_json(args.report, monitor_report(result, catalog, acquisition_state(archive_root), args.repository))
    print(f"manifests={len(result['manifests'])} candidates={len(result['candidates'])} checked={result['checked_this_run']} pending={len(result['pending_manifest_urls'])}")
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
