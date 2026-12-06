#!/usr/bin/env python3
"""Reconcile every recorded archive asset with GitHub Release metadata."""

from __future__ import annotations

import argparse
import json
import subprocess
import urllib.error
import os
import tempfile
from datetime import datetime, timezone
from pathlib import Path

from sonos_firmware.releases import remote_assets, graphql_assets
from sonos_firmware.storage import atomic_json


def walk_release_records(value, source: str, expected: dict, repository=None, *, inherited_tag=None,
                         inherited_repository=None, published=False) -> None:
    if isinstance(value, dict):
        if value.get('artifact_status') not in {None, 'preserved'} or value.get('published') is False:
            return
        tag = value.get("release_tag") or inherited_tag
        name = value.get("release_asset") or value.get("filename")
        owner = value.get('repository') or inherited_repository
        url = value.get('release_url') or ''
        if not value.get('repository') and url.startswith('https://github.com/'):
            owner = '/'.join(url.split('/')[3:5])
        matches_repository = not repository or not owner or owner.lower() == repository.lower()
        published = published or value.get('status') == 'verified' or value.get('artifact_status') == 'preserved' or value.get('published') is True
        if published and tag and name and value.get("sha256") and isinstance(value.get("bytes"), int) and matches_repository:
            record = {
                "bytes": value["bytes"],
                "sha256": value["sha256"],
                "source": source,
            }
            prior = expected.get((tag, name))
            if prior and (prior['bytes'], prior['sha256']) != (record['bytes'], record['sha256']):
                raise ValueError(f'conflicting publication identities: {tag}/{name}')
            expected[(tag, name)] = record
        for key, child in value.items():
            if key in {'pending_captures', 'pending_publication', 'unpublished_captures'}:
                continue
            # A verified publication remains a release claim in any JSON source.
            legacy = (key in {'source_manifests', 'raw_images', 'artifacts', 'deployments',
                              'superseded_captures'} and isinstance(child, list)
                      or published and key in {'resources', 'components', 'complete_wrapper', 'bundle', 'bundles', 'alternate_bundles'})
            if source == 'data/apps/web-app-archive.json' and key == 'resources':
                # An HTTP response capture is not proof of individual Release publication.
                legacy = False
            walk_release_records(child, source, expected, repository, inherited_tag=tag, inherited_repository=owner,
                                 published=legacy)
    elif isinstance(value, list):
        for child in value:
            walk_release_records(child, source, expected, repository, inherited_tag=inherited_tag,
                                 inherited_repository=inherited_repository, published=published)


def recorded_assets(root: Path, repository=None) -> dict:
    expected = {}
    paths = {root/'data/catalog.json', *(root/'data/apps').glob('*.json')}
    if (root/'config/targets.json').exists():
        from sonos_firmware.platform.registry import targets
        for target in targets(root).values():
            if target.provider == 'release-audit':
                continue
            for relative in target.metadata:
                location = root/relative
                paths.update(location.rglob('*.json') if location.is_dir() else [location])
    for path in sorted(paths):
        if not path.exists() or path.suffix != '.json':
            continue
        walk_release_records(
            json.loads(path.read_text(encoding="utf-8")), str(path.relative_to(root)), expected, repository,
        )

    # The GPL catalog predates explicit release_tag fields. Its publication
    # convention is stable and documented as gpl-<release>.
    gpl_path = root / "data/gpl/wayback-catalog.json"
    if gpl_path.exists():
        gpl = json.loads(gpl_path.read_text(encoding="utf-8"))
        for release in gpl["releases"]:
            tag = f"gpl-{release['release']}"
            artifacts = [
                item
                for item in release.get("artifacts", [])
                if item.get("downloaded") and item.get("local_sha256")
            ]
            for item in artifacts:
                walk_release_records({'release_tag': tag, 'release_asset': item['filename'],
                    'bytes': item['local_bytes'], 'sha256': item['local_sha256'],
                    'repository': item.get('repository'), 'release_url': item.get('release_url', '')},
                    str(gpl_path.relative_to(root)), expected, repository, published=True)
            if not any(item["filename"] == "gpl.html" for item in artifacts):
                index = release["index"]
                walk_release_records({'release_tag': tag, 'release_asset': 'gpl.html',
                    'bytes': index['bytes'], 'sha256': index['sha256']},
                    f'{gpl_path.relative_to(root)}:index', expected, repository, published=True)
    live_path = root / "data/gpl/live/artifacts.json"
    if live_path.exists():
        live = json.loads(live_path.read_text(encoding="utf-8"))
        for version, items in live.get("artifacts", {}).items():
            for item in items.values():
                if not item.get("published") or not item.get("sha256") or not isinstance(item.get("bytes"), int):
                    continue
                tag = item.get("release_tag") or f"gpl-{version}"
                name = item.get("release_asset") or item["filename"]
                walk_release_records({**item, 'release_tag': tag, 'release_asset': name},
                                     str(live_path.relative_to(root)), expected, repository, published=True)
    return expected



class ReleaseAuditUnavailable(Exception):
    """GitHub cannot serve its Release inventory at the moment."""


def github_assets(repository: str) -> tuple[int, dict]:
    result = subprocess.run(
        ["gh", "api", "--paginate", "--slurp",
         f"repos/{repository}/releases?per_page=100"],
        capture_output=True, text=True,
    )
    if result.returncode:
        message = result.stderr.strip()
        if ("rate limit exceeded" in message.lower() or "secondary rate limit" in message.lower()
                or any(f"HTTP {code}" in message for code in (429, 502, 503, 504))):
            raise ReleaseAuditUnavailable(message)
        result.check_returncode()
    pages = json.loads(result.stdout)
    releases = [release for page in pages for release in page]
    assets = {}
    for release in releases:
        try:
            observed = remote_assets(repository, release['tag_name'])
        except urllib.error.HTTPError as error:
            # A release listed by the authenticated API can be invisible to
            # anonymous REST access (for example a private or draft release).
            if error.code != 404:
                raise
            error.close()
            observed = {item['name']: item for item in graphql_assets(repository, release['tag_name'])}
        for name, asset in observed.items():
            assets[(release["tag_name"], name)] = {
                "bytes": asset["size"],
                "sha256": (asset.get("digest") or "").removeprefix("sha256:"),
                "url": asset["browser_download_url"],
                **({'created_at': asset['created_at']} if asset.get('created_at') else {}),
            }
    return len(releases), assets


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--repo", help="GitHub OWNER/REPO; defaults to the current repository")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument('--recover-documents', action='store_true',
                        help='CI: restore source receipts from verified owned publication captures')
    args = parser.parse_args()
    if args.recover_documents and os.environ.get('GITHUB_ACTIONS') != 'true':
        parser.error('source document recovery runs in CI')
    root = Path(__file__).resolve().parents[2]
    repository = args.repo or subprocess.check_output(
        ["gh", "repo", "view", "--json", "nameWithOwner", "--jq", ".nameWithOwner"],
        text=True,
    ).strip()
    expected = recorded_assets(root, repository)
    try:
        release_total, actual = github_assets(repository)
    except ReleaseAuditUnavailable as error:
        # Preserve the last completed audit and its verified provenance.
        # A failed GitHub quota check is not a new comparison of assets.
        previous = json.loads(args.output.read_text()) if args.output.exists() else {}
        previous.update(schema_version=1, repository=repository, status='partial',
                        deferred_at=datetime.now(timezone.utc).isoformat(),
                        source_error={'source': 'github-releases', 'error': str(error)[:800]})
        atomic_json(args.output, previous)
        print('GitHub Release inventory unavailable; audit deferred without losing prior evidence')
        return 0
    recovery = None
    if args.recover_documents:
        from sonos_firmware.firmware_archive import reconcile_documents
        prior = json.loads(args.output.read_text()).get('document_recovery', {}) if args.output.exists() else {}
        unrecorded = {key: row for key, row in actual.items()
                      if key not in expected}
        with tempfile.TemporaryDirectory(prefix='sonos-document-recovery-') as temporary:
            recovery = reconcile_documents(root, repository, unrecorded, Path(temporary), previous=prior)
        for row in recovery['verified']:
            actual[(row['release_tag'], row['release_asset'])]['sha256'] = row['sha256']
        expected = recorded_assets(root, repository)
    missing = []
    mismatched = []
    for key, record in sorted(expected.items()):
        observed = actual.get(key)
        identity = {"release_tag": key[0], "release_asset": key[1]}
        if observed is None:
            missing.append({**identity, **record})
        elif observed["bytes"] != record["bytes"] or observed["sha256"] != record["sha256"]:
            mismatched.append({**identity, "expected": record, "observed": observed})
    extras = [
        {"release_tag": tag, "release_asset": name, **actual[(tag, name)]}
        for tag, name in sorted(set(actual) - set(expected))
    ]
    # An asset whose exact bytes are already recorded under another release is
    # a duplicate publication, not an unexplained one. Distinguishing the two
    # keeps the remaining unrecorded assets actionable.
    by_digest = {}
    for (tag, name), record in expected.items():
        by_digest.setdefault(record["sha256"], []).append({"release_tag": tag, "release_asset": name})
    for extra in extras:
        extra["recorded_as"] = by_digest.get(extra["sha256"], [])
    duplicated = [extra for extra in extras if extra["recorded_as"]]
    foreign = {(row['release_tag'], row['release_asset']): row for row in
               (recovery or {}).get('external_origins', [])}
    external = [{**extra, 'origin_host': proof['origin_host'], 'origin_sha256': proof['origin_sha256']}
                for extra in extras if not extra['recorded_as'] and
                (proof := foreign.get((extra['release_tag'], extra['release_asset']))) and
                proof['sha256'] == extra['sha256'] and proof['bytes'] == extra['bytes']]
    external_names = {(extra['release_tag'], extra['release_asset']) for extra in external}
    unexplained = [extra for extra in extras if not extra["recorded_as"] and
                   (extra['release_tag'], extra['release_asset']) not in external_names]
    report = {
        "schema_version": 1,
        "checked": datetime.now(timezone.utc).isoformat(),
        "repository": repository,
        "release_total": release_total,
        "github_asset_total": len(actual),
        "recorded_asset_total": len(expected),
        "missing_total": len(missing),
        "mismatched_total": len(mismatched),
        "unrecorded_extra_total": len(extras),
        "duplicated_extra_total": len(duplicated),
        "external_origin_extra_total": len(external),
        "unexplained_extra_total": len(unexplained),
        "missing": missing,
        "mismatched": mismatched,
        "unrecorded_extras": extras,
        "duplicated_extras": duplicated,
        "external_origin_extras": external,
        "unexplained_extras": unexplained,
        'status': 'partial' if missing or mismatched or unexplained else 'ok',
    }
    if recovery is not None:
        report['document_recovery'] = recovery
        if recovery.get('errors') or recovery.get('pending') or recovery.get('status') == 'partial':
            report['status'] = 'partial'
    atomic_json(args.output, report)
    print(
        f"releases={release_total} github={len(actual)} recorded={len(expected)} "
        f"missing={len(missing)} mismatched={len(mismatched)} extras={len(extras)} "
        f"duplicated={len(duplicated)} unexplained={len(unexplained)}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
