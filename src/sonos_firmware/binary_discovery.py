"""Feed verified archived binaries back into independent GPL discovery."""
from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
import tarfile
import tempfile
from datetime import datetime, timezone
from pathlib import Path

from .deadline import winding_down
from . import gpl_archive, gpl_binary_evidence
from .releases import download_verified
from .retry import checkpoint, select
from .storage import atomic_json, file_sha256


def _load(path, default):
    return json.loads(path.read_text()) if path.exists() else default


def preserved_sources(root, repository, errors=None):
    """Normalize the archive's own publication receipts, not external URL lists."""
    sources = {}
    errors = errors if errors is not None else []

    def add(row, provenance, inherited_tag=None, *, container=None):
        digest, size, name = row.get('sha256'), row.get('bytes'), row.get('release_asset')
        tag = row.get('release_tag') or inherited_tag
        if (not isinstance(digest, str) or len(digest) != 64 or any(c not in '0123456789abcdef' for c in digest)
            or not isinstance(size, int) or isinstance(size, bool) or size <= 0 or not tag or not name):
            return
        if not isinstance(name, str) or Path(name).name != name or name in {'.', '..'}:
            errors.append({'metadata': provenance, 'error': 'preserved release asset must be a basename'})
            return
        if row.get('repository') and row['repository'] != repository:
            return
        url = row.get('release_url')
        if url and not url.startswith(f'https://github.com/{repository}/releases/download/'):
            return
        publication = {'release_tag': tag, 'release_asset': name, 'sha256': digest, 'bytes': size,
                       'metadata': provenance}
        if container is not None:
            publication['bundle'] = {key: container[key] for key in
                                     ('release_tag', 'release_asset', 'sha256', 'bytes')}
        group = sources.setdefault(digest, {'sha256': digest, 'sources': []})
        if publication not in group['sources']:
            group['sources'].append(publication)

    paths = set((root/'data/apps').glob('*archive.json')) | {root/'data/catalog.json'}
    if (root/'config/targets.json').exists():
        from .platform.registry import targets
        for target in targets(root).values():
            for relative in target.metadata:
                location = root/relative
                paths.update(location.rglob('*.json') if location.is_dir() else [location])

    def rows(document, key):
        value = document.get(key, [])
        return [row for row in value if isinstance(row, dict)] if isinstance(value, list) else []

    for path in sorted(paths):
        if not path.exists() or path.suffix != '.json':
            continue
        provenance = str(path.relative_to(root))
        try:
            document = _load(path, {})
        except (ValueError, OSError) as error:
            errors.append({'metadata': provenance, 'error': str(error)})
            continue
        if not isinstance(document, dict):
            continue
        for row in rows(document, 'artifacts'):
            add(row, provenance)
            for component in rows(row, 'components'):
                if component.get('verified') is not False:
                    add(component, provenance, row.get('release_tag'))
            if isinstance(row.get('complete_wrapper'), dict):
                add(row['complete_wrapper'], provenance, row.get('release_tag'))
        for deployment in rows(document, 'deployments'):
            container = deployment.get('bundle') or {}
            for resource in rows(deployment, 'resources'):
                if resource.get('outcome') != 'captured' or not resource.get('file'):
                    continue
                if resource.get('status') == 'verified':
                    add(resource, provenance, deployment.get('release_tag'))
                # Older web captures published their response bodies only inside
                # complete bundles. Do not invent standalone Release assets.
                if all(container.get(key) for key in ('release_tag', 'release_asset', 'sha256', 'bytes')):
                    add(resource, provenance, deployment.get('release_tag'), container=container)
        for package in rows(document, 'packages'):
            if package.get('artifact_status') == 'preserved':
                inventory = package.get('inventory', {}).get('publications', {}).get('bundle', {})
                if inventory.get('status') == 'verified':
                    add(inventory, provenance)
        for row in rows(document, 'raw_images'):
            add(row, provenance)
        for package in rows(document, 'packages'):
            if package.get('artifact_status') == 'preserved':
                add(package, provenance)
    return list(sources.values())



def acquire_embedded(source, destination, repository, acquire, cache):
    """Extract one verified body from a separately verified publication bundle."""
    bundle = source['bundle']
    cache.mkdir(parents=True, exist_ok=True)
    archive_path = cache / (bundle['sha256'] + '.tar.gz')
    acquire(bundle, archive_path, repository)
    # A bundle can contain captures with different internal paths. Its content,
    # not an inferred filename, identifies the independently verified source.
    try:
        with tarfile.open(archive_path, 'r:gz') as archive:
            for member in archive:
                if not member.isfile() or member.size != source['bytes']:
                    continue
                with archive.extractfile(member) as reader:
                    digest = hashlib.sha256()
                    for block in iter(lambda: reader.read(1024 * 1024), b''):
                        digest.update(block)
                if digest.hexdigest() == source['sha256']:
                    with archive.extractfile(member) as reader, destination.open('xb') as writer:
                        shutil.copyfileobj(reader, writer, 1024 * 1024)
                    return
    except tarfile.TarError as error:
        raise OSError('verified web bundle is not a readable tar archive') from error
    raise FileNotFoundError('verified web bundle lacks the recorded resource bytes')


def discover_preserved(root, work, repository, *, acquire=download_verified, scan=None):
    path = root/'data/gpl/live/binary-evidence.json'
    document = _load(path, {'schema_version': 1, 'scans': {}, 'version_evidence': {}, 'repositories': {}})
    if document.get('schema_version') != 1:
        raise ValueError('unsupported binary discovery checkpoint schema')
    records = document.setdefault('repositories', {}).setdefault(repository, {})
    errors = []
    sources = preserved_sources(root, repository, errors)
    scanner_digest = hashlib.sha256(Path(gpl_binary_evidence.__file__).read_bytes() +
                                    Path(gpl_archive.__file__).read_bytes()).hexdigest()
    settings = {'scanner': scanner_digest}
    revision = hashlib.sha256(json.dumps(settings, sort_keys=True).encode()).hexdigest()
    revisions = document.setdefault('revisions', {})
    revisions[revision] = settings
    compatible = {key for key, value in revisions.items() if value.get('scanner') == scanner_digest}
    eligible = {key: row for key, row in records.items() if row.get('revision') in compatible}
    for key, row in list(eligible.items()):
        if row.get('status') == 'scanned':
            eligible[key] = {**row, 'next_attempt_at': '9999-01-01T00:00:00+00:00'}
    for candidate in sources:
        candidate['source_revision'] = hashlib.sha256(json.dumps(candidate['sources'], sort_keys=True).encode()).hexdigest()
        previous = eligible.get(candidate['sha256'], {})
        if previous.get('status') == 'failed' and previous.get('source_revision') != candidate['source_revision']:
            eligible.pop(candidate['sha256'], None)
    queue = select(sources, eligible, key=lambda row: row['sha256'])
    work.mkdir(parents=True, exist_ok=True)
    attempted = 0

    def save():
        found = {}
        for capture in document['scans'].values():
            for version, refs in capture['version_evidence'].items():
                for ref in refs:
                    label = f"binary:{capture['filename']}:{ref.get('entry') or '<raw>'}:{ref['offset']}:{ref['format']}"
                    found.setdefault(version, set()).add(label)
        document['version_evidence'] = {key: sorted(value) for key, value in sorted(found.items())}
        pending = sum(records.get(row['sha256'], {}).get('status') != 'scanned' or
                      records.get(row['sha256'], {}).get('revision') not in compatible for row in sources)
        failures = [{'sha256': row['sha256'], 'error': records[row['sha256']].get('error')}
                    for row in sources if records.get(row['sha256'], {}).get('status') == 'failed']
        document.update(updated=datetime.now(timezone.utc).isoformat(), repository=repository,
                        attempted_this_run=attempted, pending_total=pending, errors=errors + failures,
                        status='partial' if pending or errors or failures else 'ok')
        atomic_json(path, document)

    with tempfile.TemporaryDirectory(dir=work, prefix='verified-bundles-') as bundle_cache:
        for candidate in queue:
            if winding_down():
                break
            identity = candidate['sha256']
            attempted += 1
            next_source = records.get(identity, {}).get('next_source', 0)
            try:
                locations = candidate['sources']
                if not locations:
                    raise ValueError('preserved source has no verified download location')
                start = next_source % len(locations)
                locations = locations[start:] + locations[:start]
                with tempfile.TemporaryDirectory(dir=work, prefix='binary-') as temporary:
                    last_error = None
                    for source in locations:
                        next_source = (next_source + 1) % len(locations)
                        payload = Path(temporary)/source['release_asset']
                        try:
                            if 'bundle' in source:
                                acquire_embedded(source, payload, repository, acquire, Path(bundle_cache))
                            else:
                                acquire(source, payload, repository)
                            if payload.stat().st_size != source['bytes'] or file_sha256(payload) != identity:
                                raise ValueError('binary discovery source does not match its preservation receipt')
                            break
                        except (OSError, subprocess.CalledProcessError) as error:
                            payload.unlink(missing_ok=True)
                            last_error = error
                    else:
                        raise last_error
                    named_archive = next((row['release_asset'] for row in candidate['sources']
                        if row['release_asset'].lower().endswith(gpl_binary_evidence.TAR_SUFFIXES)), payload.name)
                    inspection = payload.parent/named_archive
                    if inspection != payload:
                        inspection.hardlink_to(payload)
                    result = (scan or gpl_binary_evidence.scan_binary)(inspection)
                previous = document['scans'].get(identity, {})
                evidence = previous.get('version_evidence', {})
                for version, refs in result['version_evidence'].items():
                    retained = evidence.setdefault(version, [])
                    retained.extend(ref for ref in refs if ref not in retained)
                result.update(sources=candidate['sources'], verified_source=source, revision=revision, version_evidence=evidence,
                              checked_at=datetime.now(timezone.utc).isoformat())
                if evidence or not result['complete']:
                    document['scans'][identity] = result
                else:
                    document['scans'].pop(identity, None)
                records[identity] = {'status': 'scanned' if result['complete'] else 'partial', 'revision': revision,
                                     'bytes_scanned': result.get('bytes_scanned', 0)}
                if not result['complete']:
                    records[identity].update(checkpoint(eligible.get(identity)))
            except (OSError, subprocess.CalledProcessError) as error:
                records[identity] = {**checkpoint(records.get(identity)), 'status': 'failed',
                                     'revision': revision, 'source_revision': candidate['source_revision'],
                                     'next_source': next_source, 'error': str(error)}
            save()
    save()
    return document
