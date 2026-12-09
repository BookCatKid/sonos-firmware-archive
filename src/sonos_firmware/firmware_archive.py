"""Preserve exact firmware captures independently of filenames and extraction."""
from __future__ import annotations

import json
import hashlib
import re
import os
import struct
import subprocess
import tempfile
import urllib.error
from urllib.parse import urlsplit, urljoin
from datetime import datetime, timezone
from itertools import zip_longest
from pathlib import Path

from .deadline import winding_down
from .discovery import download, DownloadFailure, parse_manifest
from .releases import ensure_release, publish_verified, verified_asset, publication_receipt, receipt_matches_repository
from .retry import checkpoint, select, due, error_checkpoint, RequestBackoff
from .storage import atomic_json, file_sha256
from .upd import parse_file
from .archive_replay import capture_host


def document_name(item):
    """Immutable source document identity includes captured bytes and origin."""
    origin = hashlib.sha256(item['url'].encode()).hexdigest()
    if item.get('document_type') == 'landing-page':
        suffix = item.get('metadata', {}).get('format', 'html')
        suffix = suffix if suffix in {'js', 'mjs', 'json', 'html'} else 'html'
        return f"page-{item['sha256']}-{origin}.{suffix}"
    return f"manifest-{item['sha256']}-{origin}.upm"


def candidate_is_preserved(candidate, packages):
    def secure(url):
        return 'https://' + url[7:] if url.startswith('http://') else url
    url = secure(candidate['url'])
    return any(package.get('artifact_status') == 'preserved' and url in
               {secure(source) for source in [package.get('source_url', ''), *package.get('source_urls', [])]}
               for package in packages)


def catalog_at(path):
    return json.loads(path.read_text()) if path.exists() else {
        'schema_version': 1, 'source_manifests': [], 'packages': [], 'raw_images': []}


def document_publication(record, repository):
    proof = record.get('publications', {}).get(repository) or record.get('publication', {})
    return proof if (proof.get('status') == 'verified' and proof.get('repository') == repository and
                     proof.get('sha256') == record['sha256'] and proof.get('bytes') == record['bytes']) else None


def register_document(path, manifest, publication):
    if (publication.get('status') != 'verified' or not publication.get('repository') or
            publication.get('sha256') != manifest['sha256'] or publication.get('bytes') != manifest['bytes']):
        raise ValueError('manifest has no matching verified publication')
    catalog = catalog_at(path)
    collection = 'source_documents' if manifest.get('document_type') == 'landing-page' else 'source_manifests'
    rows = catalog.setdefault(collection, [])
    record = next((row for row in rows if row.get('sha256') == manifest['sha256']
                   and row.get('source_url') == manifest['url']), None)
    if record is None:
        record = {'sha256': manifest['sha256'], 'bytes': manifest['bytes'], 'source_url': manifest['url']}
        rows.append(record)
    prior_locations = [record.get('publication', {}),
                       record.get('publications', {}).get(publication['repository'], {})]
    if record.get('release_tag') and record.get('release_asset'):
        legacy = {key: record[key] for key in ('release_tag', 'release_asset', 'release_url',
            'sha256', 'bytes', 'published', 'artifact_status') if key in record}
        owner = record.get('publication', {}).get('repository') or record.get('repository')
        if not owner and (legacy.get('release_url') or '').startswith('https://github.com/'):
            owner = '/'.join(legacy['release_url'].split('/')[3:5])
        legacy['repository'] = owner or publication['repository']
        if (collection == 'source_manifests' and legacy.get('published') is not False and
                legacy.get('artifact_status') in {None, 'preserved'}):
            # Preserve the existing legacy claim without upgrading it to a
            # newly verified publication receipt.
            legacy['published'] = True
        prior_locations.append(legacy)
    def location(proof):
        return ((proof.get('repository') or publication['repository']).lower(),
                proof.get('release_tag'), proof.get('release_asset'))
    alternatives = record.get('alternate_publications', [])
    for prior in prior_locations:
        if (prior.get('release_tag') and prior.get('release_asset') and
            prior.get('sha256') == record['sha256'] and prior.get('bytes') == record['bytes'] and
            location(prior) != location(publication) and
                not any(location(item) == location(prior) for item in alternatives)):
            alternatives.append(prior)
    if alternatives:
        record['alternate_publications'] = alternatives
    if 'published' in record:
        record['published'] = True
    if 'artifact_status' in record:
        record['artifact_status'] = 'preserved'
    for field in ('repository', 'release_url'):
        if field in record:
            record[field] = publication[field]
    if manifest.get('advertised_by'):
        record['advertised_by'] = manifest['advertised_by']
    meta = manifest.get('metadata', {})
    if manifest.get('document_type'):
        record.update(document_type=manifest['document_type'], metadata=meta)
    publications = record.setdefault('publications', {})
    prior = record.get('publication', {})
    if prior.get('repository'):
        publications[prior['repository']] = prior
    publications[publication['repository']] = publication
    record.update(version=meta.get('system_version') or meta.get('default_version') or 'unknown',
                  default_version=meta.get('default_version'), revision=meta.get('revision'),
                  filename=publication['release_asset'], release_tag=publication['release_tag'],
                  release_asset=publication['release_asset'], publication=publication)
    record.setdefault('provenance', manifest.get('provenance', 'independent-public-protocol-discovery'))
    if manifest.get('fetched_from'):
        retrieval = {'url': manifest['fetched_from'], **({'archive_capture': manifest['archive_capture']}
                     if manifest.get('archive_capture') else {})}
        if retrieval not in record.setdefault('retrievals', []):
            record['retrievals'].append(retrieval)
    atomic_json(path, catalog)
    return record


def _historical_origins(root, paths, wanted, history):
    """Resume optional searches of this checkout's own metadata changes."""
    if not wanted:
        return
    specs = [(':(literal)'+str(path) if path.suffix == '.json' else
              ':(glob)'+str(path).rstrip('/')+'/**/*.json') for path in sorted(paths)]
    try:
        log = subprocess.check_output(['git', 'log', '--format=%H %ct', 'HEAD', '--', *specs],
            cwd=root, text=True, stderr=subprocess.DEVNULL, timeout=30)
    except (OSError, subprocess.SubprocessError):
        history['status'] = 'unavailable'
        return
    commits = [line.split() for line in log.splitlines()]
    checked = history.setdefault('checked_commits', {})
    retries = history.setdefault('retries', {})
    revisions = {revision for revision, _ in commits}
    def remaining():
        return any(revisions-set(checked.get(identity, [])) for identity in wanted
                   if identity not in history.get('matches', {}))
    origins = list(wanted)
    position = history.get('next_origin', 0)
    for _ in origins:
        origin = origins[position % len(origins)]
        position += 1
        seen = set(checked.get(origin, []))
        pending = [(revision, int(stamp)) for revision, stamp in commits if revision not in seen and due(retries.get(revision))]
        if pending:
            break
    else:
        history['status'] = 'deferred' if remaining() else 'searched'
        return
    history['next_origin'] = position
    if wanted[origin] is not None:
        pending.sort(key=lambda row: abs(row[1]-wanted[origin]))
    failed = False
    for revision, _ in pending:
        if winding_down():
            break
        try:
            changes = subprocess.check_output(['git', 'show', '--format=', '--no-ext-diff',
                '--no-textconv', '--unified=0', revision, '--', *specs], cwd=root,
                text=True, errors='replace', stderr=subprocess.DEVNULL, timeout=30)
        except (OSError, subprocess.SubprocessError) as error:
            retries[revision] = {**error_checkpoint(error, retries.get(revision)), 'error_type': type(error).__name__}
            history['status'] = 'unavailable'
            failed = True
            continue
        retries.pop(revision, None)
        for match in re.finditer(r'"https?://(?:[^"\\]|\\.)*"', changes):
            try:
                url = json.loads(match[0])
            except ValueError:
                continue
            secure = 'https://'+url[7:] if url.startswith('http://') else url
            for value in {url, secure, url.split('#', 1)[0], secure.split('#', 1)[0]}:
                identity = hashlib.sha256(value.encode()).hexdigest()
                if identity in wanted:
                    history.setdefault('matches', {})[identity] = {'url': url, 'commit': revision}
        for identity in wanted:
            if revision not in checked.setdefault(identity, []):
                checked[identity].append(revision)
        if all(identity in history.get('matches', {}) for identity in wanted):
            break
    history['status'] = 'unavailable' if failed else 'partial' if remaining() else 'searched'


def reconcile_documents(root, repository, assets, work, *, previous=None, fetch=None):
    """Restore interrupted source receipts using publication and origin digests.

    Unattributed captures remain pending. Release filenames alone never become
    first-party discovery evidence. The caller supplies unrecorded publications;
    acquisition uses the normal verified downloader in an ephemeral CI directory.
    """
    from .releases import download_verified
    from .source_links import discover_urls
    from .source_urls import sonos_url
    if fetch is None and os.environ.get('GITHUB_ACTIONS') != 'true':
        raise ValueError('source document recovery runs in CI; local tests must supply fixture acquisition')
    fetch = fetch or download_verified
    state = {**(previous or {}), 'observations': dict((previous or {}).get('observations', {}))}
    backoff = RequestBackoff(state, repository)
    urls, origin_hosts, origin_urls = {}, {}, {}
    def remember(value):
        if isinstance(value, dict):
            for key, child in value.items():
                remember(key)
                remember(child)
        elif isinstance(value, list):
            for child in value:
                remember(child)
        elif isinstance(value, str):
            secure = 'https://'+value[7:] if value.startswith('http://') else value
            if value.startswith(('https://', 'http://')):
                try:
                    host = urlsplit(value).hostname
                except ValueError:
                    return
                for origin in {value, secure, value.split('#', 1)[0], secure.split('#', 1)[0]}:
                    identity = hashlib.sha256(origin.encode()).hexdigest()
                    if host:
                        origin_hosts[identity] = host
                        origin_urls[identity] = origin
                    if sonos_url(secure):
                        urls[identity] = origin
    paths = {root/'data/catalog.json', root/'data/discovery/firmware-frontier.json',
             *(root/'data/apps').glob('*.json')}
    history_paths = {Path('data/catalog.json'), Path('data/discovery/firmware-frontier.json'), Path('data/apps')}
    if (root/'config/targets.json').exists():
        from .platform.registry import targets
        for target in targets(root).values():
            for relative in target.metadata:
                history_paths.add(Path(relative))
                location = root/relative
                paths.update(location.rglob('*.json') if location.is_dir() else [location])
    for path in sorted(paths):
        if path.is_file() and path.suffix == '.json':
            remember(json.loads(path.read_text()))
    candidates = []
    for (tag, name), asset in sorted(assets.items()):
        if not re.fullmatch(r'manifest-snapshots-\d{4}-\d{2}-\d{2}(?:-part-\d+)?', tag):
            continue
        match = re.fullmatch(r'(page|manifest)-([0-9a-f]{64})-([0-9a-f]{64})\.(html|js|mjs|json|upm)', name)
        if not match or (match[1] == 'manifest') != (match[4] == 'upm'):
            continue
        identity = json.dumps([tag, name, asset.get('sha256'), asset.get('bytes')])
        candidates.append({'identity': identity, 'tag': tag, 'name': name, 'asset': asset,
                           'digest': match[2], 'origin': match[3], 'kind': match[1], 'format': match[4]})
    history = state.setdefault('origin_history', {})
    for row in state['observations'].values():
        if row.get('state') == 'external-origin':
            remember(row.get('origin_url'))
    for row in history.get('matches', {}).values():
        remember(row['url'])
    wanted = {}
    for row in candidates:
        if row['origin'] not in origin_hosts:
            try:
                stamp = row['asset'].get('created_at')
                created = datetime.fromisoformat(stamp.replace('Z', '+00:00')).timestamp() if isinstance(stamp, str) else None
            except (ValueError, TypeError, OverflowError, OSError):
                created = None
            wanted[row['origin']] = created
    _historical_origins(root, history_paths, wanted, history)
    for row in history.get('matches', {}).values():
        remember(row['url'])
    external = {}
    for row in candidates:
        prior = state['observations'].get(row['identity'], {})
        if (prior.get('state') == 'external-origin' and prior.get('sha256') == row['digest'] == row['asset'].get('sha256')
                and prior.get('bytes') == row['asset']['bytes'] and
                prior.get('origin_sha256') == row['origin'] and
                row['origin'] in origin_hosts and
                prior.get('origin_host') == origin_hosts.get(row['origin']) and
                not sonos_url('https://'+prior.get('origin_host', '')+'/')):
            external[row['identity']] = {key: prior[key] for key in
                ('release_tag', 'release_asset', 'sha256', 'bytes', 'origin_sha256', 'origin_host')}
    result = {**state, 'recovered': [], 'verified': [], 'external_origins': list(external.values()),
              'errors': [], 'pending': len(candidates)-len(external)}
    if backoff.paused('document-downloads'):
        result['status'] = 'partial' if result['pending'] else 'ok'
        return result
    eligible = {key: dict(value) for key, value in state['observations'].items()}
    for row in candidates:
        prior = eligible.get(row['identity'], {})
        if prior.get('state') == 'origin-unresolved' and not prior.get('origin_known') and row['origin'] in origin_hosts:
            prior.pop('next_attempt_at', None)
    chosen = select(candidates, eligible, key=lambda row: row['identity'])
    for row in chosen:
        if winding_down():
            break
        external.pop(row['identity'], None)
        prior = state['observations'].get(row['identity'], {})
        asset, digest = row['asset'], row['digest']
        capture = {'release_tag': row['tag'], 'release_asset': row['name'],
                   'sha256': digest, 'bytes': asset['bytes']}
        observation = {'release_tag': row['tag'], 'release_asset': row['name'],
                       'origin_sha256': row['origin'], 'state': 'origin-unresolved'}
        try:
            if asset.get('sha256') and asset['sha256'] != digest:
                raise ValueError('capture filename conflicts with the published digest')
            if not isinstance(asset['bytes'], int) or isinstance(asset['bytes'], bool) or asset['bytes'] <= 0:
                raise ValueError('invalid document receipt size')
            origin = urls.get(row['origin'])
            work.mkdir(parents=True, exist_ok=True)
            destination = work/digest
            fetch(capture, destination, repository)
            body = destination.read_bytes()
            if len(body) != asset['bytes'] or hashlib.sha256(body).hexdigest() != digest:
                raise ValueError('source document body conflicts with its capture identity')
            for url in discover_urls('', body):
                remember(url)
            metadata = {'format': row['format']}
            if row['kind'] == 'manifest':
                metadata, parsed = parse_manifest(destination, origin)
                remember(metadata)
                for candidate in parsed:
                    remember(urljoin(candidate.url, 'update.upm'))
                if metadata.get('base_url'):
                    remember(urljoin(metadata['base_url'], 'update.upm'))
            origin = urls.get(row['origin'])
            if row['kind'] == 'manifest' and origin is not None:
                metadata, _ = parse_manifest(destination, origin)
            backoff.clear('document-downloads')
            result['verified'].append(capture)
            observation.update(sha256=digest, bytes=asset['bytes'], origin_known=row['origin'] in origin_hosts)
            if origin is not None:
                publication = publication_receipt(repository, row['tag'], row['name'], capture, asset)
                manifest = {'url': origin, 'sha256': digest, 'bytes': asset['bytes'], 'metadata': metadata,
                            'provenance': 'recovered-publication-with-matching-content-and-origin-digests'}
                if row['kind'] == 'page':
                    manifest.update(document_type='landing-page')
                register_document(root/'data/catalog.json', manifest, publication)
                result['recovered'].append({**capture, 'source_url': origin})
                observation.update(state='recovered', source_url=origin)
            elif row['origin'] in origin_hosts and not sonos_url('https://'+origin_hosts[row['origin']]+'/'):
                observation.update(state='external-origin',
                                   origin_host=origin_hosts[row['origin']], origin_url=origin_urls[row['origin']])
                external[row['identity']] = {key: observation[key] for key in
                    ('release_tag', 'release_asset', 'sha256', 'bytes', 'origin_sha256', 'origin_host')}
        except Exception as error:
            observation.update(state='recovery-error', error_type=type(error).__name__,
                               **error_checkpoint(error, prior))
            result['errors'].append({**observation})
            backoff.failed('document-downloads', error)
            if isinstance(error, urllib.error.HTTPError):
                error.close()
        else:
            observation.update(checkpoint(prior, success=observation['state'] == 'recovered' or
                observation['state'] == 'external-origin' and bool(asset.get('sha256'))))
        state['observations'][row['identity']] = observation
        if backoff.paused('document-downloads'):
            break
    pending = len(candidates)-len(result['recovered'])-len(external)
    result.update(pending=pending, external_origins=list(external.values()), status='partial' if pending else 'ok')
    return result


def acquisition_path(root):
    return root / 'data/discovery/firmware-acquisition.json'


def acquisition_state(root, path=None):
    path = path or acquisition_path(root)
    return json.loads(path.read_text()) if path.exists() else {'schema_version': 1, 'sources': {}}


def revision(candidate):
    return {key: candidate[key] for key in ('version', 'package_model', 'bytes', 'etag', 'last_modified', 'http_status')
            if candidate.get(key) is not None}


def capture_due(candidate, observation):
    if not observation:
        return True
    if any(observation.get('revision', {}).get(key) != value for key, value in revision(candidate).items()):
        return True
    return due(observation)


def section_inventory(body):
    try:
        return {'sections': [section.to_dict() for section in parse_file(body)]}
    except ValueError as error:
        # An unsupported container must not prevent preservation of its source.
        return {'sections': [], 'inventory_error': str(error)}


def register_capture(root, capture, *, catalog_path=None):
    """Register only captured bytes whose publication was size/hash verified."""
    catalog_path = catalog_path or root / 'data/catalog.json'
    publication = capture.get('publication', {})
    if (publication.get('status') != 'verified' or publication.get('sha256') != capture['sha256']
        or publication.get('bytes') != capture['bytes'] or not publication.get('release_tag')
        or not publication.get('release_asset') or not publication.get('release_url') or not publication.get('repository')):
        raise ValueError('firmware capture has no matching verified publication receipt')
    candidate = capture['candidate']
    filename = candidate['filename']
    if not filename or Path(filename).name != filename or filename in {'.', '..'}:
        raise ValueError('firmware filename must be a basename')
    digest = capture['sha256']
    catalog = catalog_at(catalog_path)
    packages = {row['id']: row for row in catalog.get('packages', [])}
    original_id = Path(filename).stem if filename.endswith('.upd') else filename
    matches = [row for row in packages.values() if row.get('sha256') == digest and
               (row.get('filename') == filename or candidate['url'] in
                [row.get('source_url'), *row.get('source_urls', [])]) and
               row.get('package_model') == candidate['package_model']]
    if matches:
        package_id = matches[0]['id']
    elif original_id in packages and (
        packages[original_id].get('sha256') is not None or
        packages[original_id].get('package_model') != candidate['package_model']
    ):
        package_id = original_id + '--model-' + str(candidate['package_model']) + '--' + digest
    else:
        package_id = original_id
    prior = packages.get(package_id, {})
    models_path = root / 'config/models.json'
    models = json.loads(models_path.read_text()).get('models', []) if models_path.exists() else []
    model = next((row for row in models if row['package_model'] == candidate['package_model']), {})
    is_upd = filename.endswith('.upd')
    if is_upd and not capture.get('sections') and not capture.get('inventory_error'):
        raise ValueError('UPD capture has neither a section inventory nor a parser failure receipt')
    record = {**prior, 'id': package_id, 'version': prior.get('version', candidate['version']),
              'advertised_versions': sorted(set(prior.get('advertised_versions', [prior['version']] if prior else [])) | {candidate['version']}), 'package_model': candidate['package_model'],
              'product': prior.get('product') or model.get('display_name'), 'model_number': prior.get('model_number'),
              'filename': prior.get('filename', filename),
              'advertised_filenames': sorted(set(prior.get('advertised_filenames', [prior['filename']] if prior.get('filename') else [])) | {filename}),
              'artifact_type': Path(filename).suffix.removeprefix('.'),
              'bytes': capture['bytes'], 'sha256': digest, 'artifact_status': 'preserved',
              'raw_status': (prior.get('raw_status', 'pending') if prior.get('artifact_status') == 'preserved' else 'pending') if is_upd else 'not-applicable',
              'source_url': prior.get('source_url') or candidate['url'],
              'source_urls': sorted(set(prior.get('source_urls', [])) | {candidate['url']} |
                                    ({prior['source_url']} if prior.get('source_url') else set())),
              'release_tag': publication['release_tag'], 'release_asset': publication['release_asset'],
              'release_url': publication['release_url'], 'repository': publication['repository']}
    if candidate.get('advertised_by'):
        record.setdefault('advertised_sources', {})[candidate['url']] = candidate['advertised_by']
    if candidate.get('archive_captures'):
        record['discovery_evidence'] = {**prior.get('discovery_evidence', {}), **candidate['archive_captures']}
    if capture.get('fetched_from'):
        retrieval = {'url': capture['fetched_from'], **({'archive_capture': candidate['archive_capture']}
                     if candidate.get('archive_capture') else {})}
        if capture.get('memento_datetime'):
            retrieval['memento_datetime'] = capture['memento_datetime']
        record['retrievals'] = list(prior.get('retrievals', []))
        if retrieval not in record['retrievals']:
            record['retrievals'].append(retrieval)
    if capture.get('embedded_version'):
        record['embedded_version'] = capture['embedded_version']
    if prior.get('artifact_status') != 'preserved':
        record['extraction_policy'] = 'all-sections'
    if is_upd:
        manifest = root / 'data/upd' / (package_id + '.json')
        if not manifest.exists():
            atomic_json(manifest, {'package_id': package_id, 'bytes': capture['bytes'],
                                   'sha256': digest, 'sections': capture['sections'],
                                   **({'inventory_error': capture['inventory_error']} if capture.get('inventory_error') else {})})
        else:
            prior_inventory = json.loads(manifest.read_text())
            if prior_inventory.get('sha256') != digest:
                raise ValueError('existing section inventory belongs to another source capture')
            if prior_inventory.get('inventory_error') and capture.get('sections'):
                atomic_json(manifest, {'package_id': package_id, 'bytes': capture['bytes'],
                                       'sha256': digest, 'sections': capture['sections']})
    packages[package_id] = record
    catalog.update(generated=datetime.now(timezone.utc).date().isoformat(),
                   packages=sorted(packages.values(), key=lambda row: (
                       row['version'], row['package_model'] is None, row['package_model'] or 0, row['id'])))
    atomic_json(catalog_path, catalog)
    return record


def archive_candidates(root, repository, candidates, work, *, catalog_path=None, state_path=None,
                       paused_hosts=()):
    """Acquire eligible sources, retaining progress and exact interrupted captures."""
    state_path = state_path or acquisition_path(root)
    state = acquisition_state(root, state_path)
    source_id = lambda row: row.get('acquisition_id') or row['url']
    observations = state.setdefault('sources', {}).setdefault(repository, {})
    catalog_path = catalog_path or root / 'data/catalog.json'
    catalog = catalog_at(catalog_path)
    known_urls = {url for row in catalog.get('packages', []) if row.get('artifact_status') == 'preserved'
                  for url in [row.get('source_url'), *row.get('source_urls', [])] if url}
    content_key = lambda row: (row.get('sha256'), row.get('package_model'), row.get('filename'))
    # Legacy rows name an asset but have no URL or repository receipt. Treat that
    # name as a lookup hint, not proof: reuse still requires a live size/hash match.
    known_content = {
        content_key(row): row for row in catalog.get('packages', [])
        if row.get('artifact_status') == 'preserved' and row.get('release_tag') and row.get('release_asset')
        and (receipt_matches_repository(row, repository) if row.get('release_url')
             else row.get('repository') in (None, repository))
    }
    current_sources = {source_id(row) for row in candidates}
    available = {source_id(row): row for row in candidates}
    for url, row in observations.items():
        if row.get('pending_publication') and url not in available:
            available[url] = row['candidate']
    candidates = list(available.values())
    # Mutable protocol roots can change while versioned backlog is draining.
    # Prioritize their first capture; the shared selector still reserves retries
    # and excludes successful captures until their refresh cadence is due.
    candidates.sort(key=lambda row: row.get('source') != 'protocol-static')
    for candidate in candidates:
        url = source_id(candidate)
        if url in known_urls and url not in observations:
            observations[url] = {'status': 'needs-refresh', 'checked_at': '', 'candidate': candidate}
        observations.setdefault(url, {'status': 'pending'})['candidate'] = candidate
    eligibility = {url: dict(row) for url, row in observations.items() if row.get('status') != 'pending'}
    for url, row in list(eligibility.items()):
        if 'revision' in row and any(row['revision'].get(key) != value for key, value in revision(row['candidate']).items()):
            del eligibility[url]
            observations[url]['status'] = 'needs-refresh'
    attempted = preserved = 0
    errors = []
    ready = set()
    blocked = set(paused_hosts)
    backoff = RequestBackoff(state, repository)

    def save():
        state.update(updated=datetime.now(timezone.utc).isoformat())
        atomic_json(state_path, state)

    # Older captures at a mutable source URL remain independently reconcilable.
    backlog = state.setdefault('unpublished_captures', [])
    pending = [row for row in backlog if row.get('repository') == repository]
    def selectable(candidate):
        host = capture_host(candidate['archive_capture']) if candidate.get('archive_capture') is not None else urlsplit(candidate['url']).hostname
        previous = observations[source_id(candidate)]
        return ((host not in blocked and not backoff.paused(host)) or previous.get('pending_publication')
                or (previous.get('status') == 'preserved' and candidate.get('archive_capture') is not None))
    recovery_jobs = [{'kind': 'recovery', 'row': row, 'key': ('recovery', id(row))} for row in pending]
    source_jobs = [{'kind': 'source', 'row': row, 'key': ('source', source_id(row))}
                   for row in candidates if selectable(row)]
    jobs_due = {('recovery', id(row)): row for row in pending}
    jobs_due.update({('source', identity): row for identity, row in eligibility.items()})
    kinds = ('source', 'recovery')
    if state.get('last_job_kind') in kinds:
        pivot = kinds.index(state['last_job_kind']) + 1
        kinds = kinds[pivot:] + kinds[:pivot]
    groups = {'source': source_jobs, 'recovery': recovery_jobs}
    chosen = [job for pair in zip_longest(*(
        select(groups[kind], jobs_due, key=lambda job: job['key']) for kind in kinds))
        for job in pair if job is not None]
    save()
    work.mkdir(parents=True, exist_ok=True)
    for job in chosen:
        if winding_down():
            break
        state['last_job_kind'] = job['kind']
        if job['kind'] == 'recovery':
            row = job['row']
            if backoff.paused('publication'):
                continue
            attempted += 1
            capture = row['capture']
            try:
                remote = verified_asset(repository, capture['release_tag'], capture['release_asset'],
                                        capture['bytes'], capture['sha256'])
                backoff.clear('publication')
                if remote is None:
                    raise ValueError('older capture is not yet visible in its release')
                capture['publication'] = publication_receipt(repository, capture['release_tag'],
                                                             capture['release_asset'], capture, remote)
                register_capture(root, capture, catalog_path=catalog_path)
                backlog.remove(row)
                preserved += 1
                backoff.clear('publication')
            except Exception as error:
                row.update(error_checkpoint(error, row), error=str(error))
                backoff.failed('publication', error)
            save()
        else:
            candidate = job['row']
            if backoff.paused('publication'):
                continue
            url = source_id(candidate)
            host = capture_host(candidate['archive_capture']) if candidate.get('archive_capture') is not None else urlsplit(candidate['url']).hostname
            previous = observations[url]
            capture = previous.get('pending_publication')
            if (host in blocked or backoff.paused(host)) and not capture and previous.get('status') != 'preserved':
                continue
            attempted += 1
            phase = 'publication'
            try:
                if previous.get('status') == 'preserved' and candidate.get('archive_capture') is not None:
                    known = next((row for row in catalog.get('packages', [])
                                  if row['id'] == previous.get('package_id') and row.get('sha256') == previous.get('sha256')), None)
                    remote = verified_asset(repository, known['release_tag'], known['release_asset'],
                                            known['bytes'], known['sha256']) if known else None
                    if remote:
                        observations[url] = {**previous, **checkpoint(previous, success=True, success_hours=168), 'candidate': candidate}
                        preserved += 1
                        save()
                        continue
                if capture:
                    tag, name = capture['release_tag'], capture['release_asset']
                    remote = verified_asset(repository, tag, name, capture['bytes'], capture['sha256'])
                    backoff.clear('publication')
                else:
                    remote = None
                if remote is None:
                    if host in blocked or backoff.paused(host):
                        continue
                    if url not in current_sources:
                        raise ValueError('pending asset not visible; waiting for source availability')
                    with tempfile.TemporaryDirectory(dir=work, prefix='firmware-') as directory:
                        phase = 'acquisition'
                        artifact = download(candidate, Path(directory))
                        if not artifact.get('downloaded'):
                            if artifact.get('download_paused') or artifact.get('download_http_status') in {403, 429}:
                                blocked.add(host)
                            raise DownloadFailure(artifact)
                        backoff.clear(host)
                        phase = 'publication'
                        body = Path(directory) / artifact['local_file']
                        inventory = section_inventory(body) if candidate['filename'].endswith('.upd') else {'sections': []}
                        sections = inventory['sections']
                        if capture and capture['sha256'] != artifact['sha256']:
                            backlog.append({'repository': repository, 'capture': capture})
                        capture = {**artifact, 'candidate': candidate, **inventory,
                                   'observation_revision': revision(candidate),
                                   'release_tag': 'firmware-' + candidate['version'], 'release_asset': artifact['release_asset']}
                        versions = [row for row in sections if row['section_type'] == 1 and row['payload_length'] == 12]
                        if len(versions) == 1:
                            with body.open('rb') as stream:
                                stream.seek(versions[0]['offset'] + 16)
                                major, minor, build = struct.unpack('<III', stream.read(12))
                            capture['embedded_version'] = f'{major}.{minor}-{build}'
                            if candidate['version'] == 'unknown':
                                capture['candidate'] = {**candidate, 'version': capture['embedded_version']}
                                capture['release_tag'] = 'firmware-' + capture['embedded_version']
                        # A new source may serve the exact bytes of a legacy-named
                        # asset. Verify its existing publication before uploading.
                        existing = known_content.get(content_key({**candidate, 'sha256': capture['sha256']}))
                        if existing:
                            remote = verified_asset(repository, existing['release_tag'], existing['release_asset'],
                                                    capture['bytes'], capture['sha256'])
                            if remote:
                                capture.update(release_tag=existing['release_tag'], release_asset=existing['release_asset'])
                        observations[url]['pending_publication'] = capture
                        save()
                        tag, name = capture['release_tag'], capture['release_asset']
                        if remote is None:
                            if tag not in ready:
                                ensure_release(repository, tag, f"Sonos firmware {capture['candidate']['version']}", 'Exact source firmware captures and inventories.')
                                ready.add(tag)
                            remote = publish_verified(repository, tag, body, capture['bytes'], capture['sha256'])
                capture['publication'] = publication_receipt(repository, tag, name, capture, remote)
                observations[url]['pending_publication'] = capture
                save()
                record = register_capture(root, capture, catalog_path=catalog_path)
                known_content[content_key(record)] = record
                checked_revision = capture.get('observation_revision', revision(capture['candidate']))
                changed = any(checked_revision.get(key) != value for key, value in revision(candidate).items())
                observations[url] = {**checkpoint(previous, success=True, success_hours=candidate.get('refresh_hours', 168)), 'candidate': candidate,
                                     'revision': checked_revision, 'sha256': capture['sha256'], 'package_id': record['id'],
                                     'status': 'needs-refresh' if changed else 'preserved'}
                preserved += 1
                backoff.clear('publication')
            except Exception as error:
                backoff.failed(host if phase == 'acquisition' else 'publication', error)
                observations[url] = {**error_checkpoint(error, previous), 'candidate': candidate, 'revision': revision(candidate),
                                     'status': 'failed', 'error': str(error)}
                if capture:
                    observations[url]['pending_publication'] = capture
                errors.append({'url': url, 'error': str(error)})
                if isinstance(error, urllib.error.HTTPError):
                    error.close()
            save()
    errors = [{'url': row['candidate']['url'], 'error': row.get('error'),
               **({'acquisition_id': url} if url != row['candidate']['url'] else {})}
              for url, row in observations.items() if row['status'] == 'failed']
    unresolved = [row for row in backlog if row.get('repository') == repository]
    errors.extend({'url': row['capture']['candidate']['url'], 'error': row['error']}
                  for row in unresolved if row.get('error'))
    pending = sum(row['status'] in ('pending', 'needs-refresh', 'failed') for row in observations.values()) + len(unresolved)
    return {'attempted': attempted, 'preserved': preserved, 'errors': errors, 'pending': pending}


def upload_receipt(path, directory, tag, repository):
    receipt = json.loads(path.read_text())
    for artifact in receipt['artifacts']:
        if not artifact.get('downloaded'):
            continue
        name = artifact.get('release_asset', artifact['local_file'])
        if not name or Path(name).name != name or name in ('.', '..'):
            raise ValueError('release asset must be a basename')
        body = (directory / artifact['local_file']).resolve()
        if not body.is_relative_to(directory.resolve()):
            raise ValueError('capture file escapes the artifact directory')
        remote = verified_asset(repository, tag, name, artifact['bytes'], artifact['sha256'])
        if body.exists():
            if body.stat().st_size != artifact['bytes'] or file_sha256(body) != artifact['sha256']:
                raise ValueError('firmware capture does not match its acquisition receipt')
            if artifact.get('filename', name).endswith('.upd'):
                artifact.update(section_inventory(body))
        if remote is None:
            if not body.exists():
                raise ValueError('unpublished capture has no staged bytes')
            # The publication name belongs to the receipt, not its staging path.
            with tempfile.TemporaryDirectory(dir=directory, prefix='publication-') as temporary:
                upload = Path(temporary) / name
                upload.hardlink_to(body)
                remote = publish_verified(repository, tag, upload, artifact['bytes'], artifact['sha256'])
        artifact['publication'] = publication_receipt(repository, tag, name, artifact, remote)
        atomic_json(path, receipt)
    return receipt


def import_receipt(root, discovery, receipt, directory):
    artifacts = {row['url']: row for row in receipt['artifacts'] if row.get('downloaded')}
    imported = []
    for candidate in discovery['candidates']:
        artifact = artifacts.get(candidate['url'])
        if not artifact:
            continue
        capture = {**artifact, 'candidate': candidate}
        if candidate['filename'].endswith('.upd') and not capture.get('sections') and not capture.get('inventory_error'):
            body = (directory / artifact.get('local_file', candidate['filename'])).resolve()
            if not body.is_relative_to(directory.resolve()):
                raise ValueError('capture file escapes the artifact directory')
            if body.stat().st_size != artifact['bytes'] or file_sha256(body) != artifact['sha256']:
                raise ValueError('firmware capture hash mismatch')
            capture.update(section_inventory(body))
        imported.append(register_capture(root, capture))
    return imported
