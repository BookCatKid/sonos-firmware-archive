#!/usr/bin/env python3
"""Capture public Sonos web deployments and optionally publish every body.

This deliberately archives only account-free resources. Redirects into login
and HTML returned for an advertised JavaScript/CSS URL are recorded as gaps,
not mislabeled as the requested asset.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

from .releases import verified_asset, publication_receipt
from .release_series import ReleaseSeries
from .storage import atomic_json
from .deadline import winding_down
from .retry import checkpoint, due, select
from .source_links import discover_urls

ROOT = Path(__file__).resolve().parents[2]
USER_AGENT = "sonos-firmware-archive/1 (+https://github.com/BookCatKid/sonos-firmware-archive)"
APPS = {
    "controller": {
        "entry_url": "https://play.sonos.com/",
        "seed_urls": ["https://play.sonos.com/manifest.webmanifest"],
        "release_tag": "apps-web-controller",
        "title": "Sonos Web controller deployment archive",
    },
    "pro": {
        "entry_url": "https://pro.sonos.com/",
        "seed_urls": [],
        "release_tag": "apps-web-pro",
        "title": "Sonos Pro web dashboard deployment archive",
    },
}
TEXT_TYPES = ("text/", "javascript", "json", "xml", "manifest")
STATIC_PREFIXES = ("/_next/static/", "/assets/", "/fonts/")


class RedirectRecorder(urllib.request.HTTPRedirectHandler):
    def __init__(self) -> None:
        self.chain: list[dict] = []

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        self.chain.append({
            "status": code,
            "url": req.full_url,
            "location": urllib.parse.urljoin(req.full_url, newurl),
        })
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def fetch(url: str) -> dict:
    redirects = RedirectRecorder()
    opener = urllib.request.build_opener(
        urllib.request.HTTPCookieProcessor(), redirects
    )
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    try:
        with opener.open(request, timeout=90) as response:
            body = response.read()
            headers = {key.lower(): value for key, value in response.headers.items()}
            return {
                "requested_url": url,
                "final_url": response.geturl(),
                "status": response.status,
                "redirects": redirects.chain,
                "headers": headers,
                "body": body,
            }
    except urllib.error.HTTPError as error:
        body = error.read()
        return {
            "requested_url": url,
            "final_url": error.geturl(),
            "status": error.code,
            "redirects": redirects.chain,
            "headers": {key.lower(): value for key, value in error.headers.items()},
            "body": body,
        }


def is_text(headers: dict) -> bool:
    content_type = headers.get("content-type", "").lower()
    return any(marker in content_type for marker in TEXT_TYPES)




def allowed_asset(url: str, host: str) -> bool:
    try:
        parsed = urllib.parse.urlsplit(url)
    except ValueError:
        return False
    if parsed.netloc != host:
        return False
    path = parsed.path
    if path in {"/manifest.webmanifest", "/favicon.ico", "/robots.txt"}:
        return True
    if not path.startswith(STATIC_PREFIXES):
        return False
    return bool(re.search(
        r"\.(?:[cm]?js|wasm|css|json|map|woff2?|ttf|otf|png|jpe?g|gif|svg|webp|avif|ico)$",
        path, re.IGNORECASE,
    ))


def web_asset_links(result: dict) -> set[str]:
    path = urllib.parse.urlsplit(result['final_url']).path.lower()
    return discover_urls(result['final_url'], result['body'],
                         quoted_relative=not path.endswith(('.js', '.mjs', '.cjs')))


def safe_asset_name(url: str, digest: str) -> str:
    suffix = Path(urllib.parse.urlsplit(url).path).suffix.lower() or '.bin'
    return f"{digest}{suffix}"


def classify(result: dict) -> str:
    requested = urllib.parse.urlsplit(result["requested_url"])
    final = urllib.parse.urlsplit(result["final_url"])
    expected_static = requested.path.startswith(STATIC_PREFIXES)
    content_type = result["headers"].get("content-type", "").lower()
    if result["status"] != 200:
        return "http-error"
    segments = set(urllib.parse.unquote(final.path).lower().split('/'))
    if not expected_static and (segments & {'login', 'signin', 'sign-in', 'authorize'} or
            final.hostname in {'login.sonos.com', 'accounts.sonos.com', 'auth.sonos.com'}):
        return 'gated-or-redirected'
    if expected_static and (final.netloc != requested.netloc or final.path != requested.path):
        return "gated-or-redirected"
    if expected_static and "text/html" in content_type:
        return "gated-or-mislabeled"
    return "captured"


def public_probe(app: str) -> dict:
    config = APPS[app]
    root = fetch(config["entry_url"])
    records = [root]
    urls = list(config["seed_urls"])
    if app == "pro":
        urls.extend(
            url for url in discover_urls(root["final_url"], root["body"])
            if "_buildManifest.js" in url or "_ssgManifest.js" in url
        )
    for url in sorted(set(urls)):
        records.append(fetch(url))
    evidence = [{
        "requested_url": item["requested_url"],
        "final_url": item["final_url"],
        "status": item["status"],
        "sha256": sha256(item["body"]),
        "bytes": len(item["body"]),
    } for item in records]
    fingerprint = sha256(json.dumps(evidence, sort_keys=True).encode())
    return {"app": app, "fingerprint": fingerprint, "resources": evidence}


def capture(
    app: str, destination: Path,
    capture_id: str | None = None, *, pending_urls=(), fetcher=None,
    initial_urls=(), authenticated=False,
) -> tuple[dict, Path]:
    config = APPS[app]
    capture_id = capture_id or datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    if Path(capture_id).name != capture_id or capture_id in {'', '.', '..'}:
        raise ValueError('capture ID must be a basename')
    capture_dir = destination / app / capture_id
    bodies_dir = capture_dir / "bodies"
    bodies_dir.mkdir(parents=True, exist_ok=False)
    host = urllib.parse.urlsplit(config["entry_url"])[1]
    queue = [config["entry_url"], *config["seed_urls"],
             *(url for url in [*initial_urls, *pending_urls] if allowed_asset(url, host))]
    fetcher = fetch if fetcher is None else fetcher
    seen: set[str] = set()
    resources: list[dict] = []
    while queue and not winding_down():
        url = queue.pop(0)
        if url in seen:
            continue
        seen.add(url)
        try:
            result = fetcher(url)
        except (OSError, ValueError) as error:
            resources.append({'requested_url': url, 'outcome': 'network-error', 'error': str(error)})
            continue
        digest = sha256(result["body"])
        outcome = classify(result)
        if (authenticated and url != config['entry_url'] and outcome == 'captured'
                and Path(urllib.parse.urlsplit(url).path).suffix.lower() in {'.js', '.css', '.json'}
                and result['body'].lstrip()[:30].lower().startswith((b'<!doctype html', b'<html'))):
            outcome = 'gated-or-mislabeled'
        if authenticated and url == config['entry_url'] and outcome == 'captured':
            # The signed-in HTML may contain account-specific data. Inspect it
            # for static URLs in memory; never archive it or its headers.
            outcome = 'authenticated-shell'
        record = {key: result[key] for key in (
            "requested_url", "final_url", "status", "redirects", "headers"
        )}
        record['outcome'] = outcome
        if authenticated:
            # Browser requests can carry private headers and redirect tokens.
            record['headers'] = {'content-type': result['headers'].get('content-type', '')}
            record['redirects'] = []
            record['final_url'] = urllib.parse.urlunsplit(
                (*urllib.parse.urlsplit(result['final_url'])[:3], '', ''))
        if not authenticated or outcome == 'captured':
            record.update(bytes=len(result['body']), sha256=digest)
        # A public login shell is useful source evidence and advertises public
        # static bundles. Preserve its actual identity without promoting the
        # requested authenticated application to a complete capture.
        public_shell = (url == config['entry_url'] and outcome == 'gated-or-redirected' and
                        result['status'] == 200 and
                        'text/html' in result['headers'].get('content-type', '').lower() and
                        urllib.parse.urlsplit(result['final_url']).scheme == 'https' and
                        urllib.parse.urlsplit(result['final_url']).netloc == host)
        if outcome == "captured" or (public_shell and not authenticated):
            name = safe_asset_name(result['final_url'] if public_shell else url, digest)
            if public_shell:
                record['evidence_type'] = 'public-login-page'
                if name.endswith('.bin'):
                    name = name[:-4] + '.html'
            relative = Path("bodies") / name
            (capture_dir / relative).write_bytes(result["body"])
            record["file"] = str(relative)
            record["release_asset"] = name
            if is_text(result["headers"]):
                for found in sorted(web_asset_links(result)):
                    if allowed_asset(found, host) and found not in seen:
                        queue.append(found)
        if outcome == 'authenticated-shell' and is_text(result['headers']):
            for found in sorted(web_asset_links(result)):
                if allowed_asset(found, host) and found not in seen:
                    queue.append(found)
        resources.append(record)
    probe_items = [{
        "requested_url": item["requested_url"], "final_url": item["final_url"],
        "status": item["status"], "sha256": item["sha256"], "bytes": item["bytes"],
    } for item in resources if 'sha256' in item and (item["requested_url"] == config["entry_url"]
       or item["requested_url"] in config["seed_urls"]
       or "_buildManifest.js" in item["requested_url"]
       or "_ssgManifest.js" in item["requested_url"])]
    probe_fingerprint = sha256(json.dumps(probe_items, sort_keys=True).encode())
    # Maintain stable deployment identity even if a later workflow resumes
    # work after its soft wind-down. Retain the richer probe as evidence of
    # mutable resources at the same public entrypoint.
    deployment_fingerprint = sha256(json.dumps(
        [{'url': row['requested_url'], 'sha256': row['sha256']} for row in resources
         if row.get('outcome') == 'captured'], sort_keys=True).encode()) if authenticated else sha256(
        json.dumps([item for item in probe_items
                    if item['requested_url'] in [config['entry_url'], *config['seed_urls']]],
                   sort_keys=True).encode())
    successful = {row['requested_url'] for row in resources
                  if row['outcome'] in {'captured', 'authenticated-shell'}}
    identity_complete = all(url in successful for url in [config['entry_url'], *config['seed_urls']])
    # A resource the deployment refuses to serve anonymously is terminal, not
    # pending work: no retry will ever retrieve it without credentials. Counting
    # it as incomplete kept a permanently red target that could no longer signal
    # a real regression. Only outcomes a retry could change remain actionable.
    terminal = {"gated-or-redirected", "gated-or-mislabeled"}
    actionable = [item for item in resources
                  if item['outcome'] != 'authenticated-shell'
                  and (authenticated or item['outcome'] not in terminal)]
    document = {
        "schema_version": 1,
        "app": app,
        "entry_url": config["entry_url"],
        "captured_at": datetime.now(timezone.utc).isoformat(),
        "capture_id": capture_id,
        "probe_fingerprint": probe_fingerprint,
        "deployment_fingerprint": deployment_fingerprint if identity_complete else None,
        "identity_complete": identity_complete,
        "resource_total": len(resources),
        "captured_total": sum(item["outcome"] == "captured" for item in resources),
        "gap_total": sum(item['outcome'] not in {'captured', 'authenticated-shell'} for item in resources),
        "gated_total": sum(item["outcome"] in terminal for item in resources),
        "actionable_gap_total": sum(item["outcome"] != "captured" for item in actionable),
        "release_tag": config["release_tag"],
        "resources": resources,
        "pending_urls": sorted(set(queue) - seen),
        # Two distinct questions. `complete` means an identified deployment was
        # fully captured. `public_capture_done` means nothing retryable remains,
        # which is true even when the deployment's own entry point is gated and
        # its identity can therefore never be established.
        "complete": (identity_complete and not (set(queue) - seen) and
                     all(item["outcome"] == "captured" for item in actionable)),
        "public_capture_done": (not (set(queue) - seen) and
                                all(item["outcome"] == "captured" for item in actionable)),
        "boundary": ("Authenticated static deployment assets only; no account pages, cookies, "
                     "API responses or session data." if authenticated else
                     "Public deployment bytes only; no login session or cloud API data."),
    }
    metadata = capture_dir / "capture.json"
    atomic_json(metadata, document)
    return document, metadata


def upload_capture(document: dict, metadata: Path, repository: str, *, known=()) -> None:
    config = APPS[document["app"]]
    document['repository'] = repository
    capture_dir = metadata.parent
    paths = {
        item["release_asset"]: capture_dir / item["file"]
        for item in document["resources"] if item.get("file")
    }
    captures = [item for item in document["resources"] if item.get("release_asset")]
    for item in captures:
        prior = next((resource for deployment in known
                      if deployment.get('repository') == repository and deployment['app'] != document['app']
                      for resource in deployment['resources']
                      if resource.get('status') == 'verified' and
                      (resource.get('sha256'), resource.get('release_asset')) ==
                      (item['sha256'], item['release_asset'])), None)
        if prior:
            remote = verified_asset(repository, prior['release_tag'], prior['release_asset'],
                                    item['bytes'], item['sha256'])
            if remote:
                item.update(publication_receipt(repository, prior['release_tag'],
                                                prior['release_asset'], item, remote))
    missing = [item for item in captures if item.get('status') != 'verified']
    series = ReleaseSeries(repository, config['release_tag'], config['title'],
                           'Account-free web deployment resources, verified by SHA-256.')
    proofs = series.publish_collection([(paths[item['release_asset']], item) for item in missing])
    for item in missing:
        item.update(proofs[item['release_asset']])
    metadata.write_text(json.dumps(document, indent=2) + "\n", encoding="utf-8")
    if series.errors:
        raise RuntimeError('web publication has unreconciled release inventories: '+str(series.errors))


def already_preserved(document: dict, deployments: list[dict], repository: str) -> bool:
    """Skip unchanged captures when their bodies already have verified publications."""
    if not document['public_capture_done']:
        return False
    observed = {(row['requested_url'], row['sha256'], row['outcome'])
                for row in document['resources'] if row.get('file')}
    if not observed:
        return False
    for prior in deployments:
        if (prior.get('repository') != repository or prior['app'] != document['app']
                or prior.get('deployment_fingerprint') != document['deployment_fingerprint']
                or not prior.get('public_capture_done')):
            continue
        published = {(row['requested_url'], row['sha256'], row['outcome'])
                     for row in prior['resources'] if row.get('status') == 'verified'}
        if observed <= published:
            return True
    return False


def update_receipt(path: Path, deployments: list[dict]) -> dict:
    existing = {"schema_version": 1, "deployments": []}
    if path.exists():
        existing = json.loads(path.read_text(encoding="utf-8"))
    for deployment in deployments:
        _mark_published(existing, deployment, deployment['repository'])
    if deployments:
        _save_receipt(path, existing, deployments[-1]['repository'])
    return existing


def _register_deployments(existing, deployments):
    by_identity = {
        (item.get('repository'), item["app"], item["deployment_fingerprint"]): item
        for item in existing["deployments"]
    }
    for deployment in deployments:
        deployment = receipt_capture(deployment)
        key = (deployment.get('repository'), deployment["app"], deployment["deployment_fingerprint"])
        prior = by_identity.get(key)
        if prior:
            resources = {(row['requested_url'], row.get('sha256')): row for row in prior['resources']}
            for row in deployment['resources']:
                if row['outcome'] == 'captured':
                    resources = {identity: value for identity, value in resources.items()
                        if value['requested_url'] != row['requested_url'] or value['outcome'] == 'captured'}
                identity = (row['requested_url'], row.get('sha256'))
                resources[identity] = row
            deployment['resources'] = list(resources.values())
            successful = {row['requested_url'] for row in resources.values() if row['outcome'] == 'captured'}
            deployment['pending_urls'] = sorted((set(prior.get('pending_urls', [])) |
                                                set(deployment.get('pending_urls', []))) - successful)
            deployment['resource_total'] = len(resources)
            deployment['captured_total'] = sum(row['outcome'] == 'captured' for row in resources.values())
            deployment['gap_total'] = sum(row['outcome'] != 'captured' for row in resources.values())
            # Merging an earlier capture must not resurrect a gated resource as
            # pending work; only outcomes a retry could change are actionable.
            terminal = {'gated-or-redirected', 'gated-or-mislabeled'}
            deployment['gated_total'] = sum(row['outcome'] in terminal for row in resources.values())
            deployment['actionable_gap_total'] = sum(
                row['outcome'] not in terminal and row['outcome'] != 'captured'
                for row in resources.values())
            deployment['complete'] = (bool(deployment.get('identity_complete')) and
                                      not deployment['pending_urls'] and
                                      not deployment['actionable_gap_total'])
            deployment['public_capture_done'] = (not deployment['pending_urls'] and
                                                 not deployment['actionable_gap_total'])
        deployment['complete'] = deployment['complete'] and deployment.get('identity_complete', True)
        for row in deployment['resources']:
            row.pop('file', None)
        by_identity[key] = deployment
    existing["deployments"] = sorted(
        by_identity.values(), key=lambda item: (item["app"], item["captured_at"])
    )
    existing["updated"] = datetime.now(timezone.utc).isoformat()
    existing["deployment_total"] = len(existing["deployments"])


def receipt_capture(document):
    """Keep the source identity without making a worker path a prerequisite."""
    result = json.loads(json.dumps(document))
    return result


def _save_receipt(path, state, repository):
    observations = state.setdefault('observations', {}).setdefault(repository, {})
    pending = [row for row in state.get('pending_captures', []) if row['repository'] == repository]
    errors = [{'app': app, 'error': row.get('error', 'incomplete web capture')}
              for app, row in observations.items() if row['status'] != 'published']
    # A successful public crawl does not prove that the controller application
    # behind login has been captured. Use the latest capture per application,
    # rather than counting historical gated snapshots as current blockers.
    latest = {}
    for deployment in state.get('deployments', []):
        if deployment.get('repository') == repository:
            app = deployment['app']
            if app not in latest or deployment['captured_at'] > latest[app]['captured_at']:
                latest[app] = deployment
    coverage = {app: {'complete': row.get('complete') is True,
                      'capture_id': row['capture_id'],
                      'scope': ('authenticated' if row.get('boundary', '').startswith('Authenticated')
                                else 'public'),
                      'captured_total': row.get('captured_total', 0),
                      'gap_total': row.get('gap_total', 0)}
                for app, row in sorted(latest.items())}
    state.update(updated=datetime.now(timezone.utc).isoformat(), repository=repository,
                 pending_total=len(pending), errors=errors, coverage=coverage,
                 status='partial' if (pending or errors or state.get('user_actions') or
                                     any(not row['complete'] for row in coverage.values())) else 'ok')
    atomic_json(path, state)


def _mark_published(state, document, repository):
    _register_deployments(state, [document])
    published = {(row.get('requested_url'), row.get('sha256')) for row in document['resources']
                 if row.get('status') == 'verified'}
    state['pending_captures'] = [row for row in state.get('pending_captures', [])
        if not (row['repository'] == repository and row['app'] == document['app'] and
            {(item.get('requested_url'), item.get('sha256')) for item in row['resources']
             if item.get('release_asset')} <= published)]
    result = next(row for row in state['deployments'] if row.get('repository') == repository
        and row['app'] == document['app'] and row['deployment_fingerprint'] == document['deployment_fingerprint'])
    observations = state.setdefault('observations', {}).setdefault(repository, {})
    done = bool(result.get('public_capture_done', result['complete']))
    observations[document['app']] = {**checkpoint(observations.get(document['app']), success=done, success_hours=1),
                                    'status': 'published' if done else 'partial'}
    return result


def archive_apps(apps, destination, receipt, repository, *, capture_id=None, upload=False):
    """Discover, capture and checkpoint independent sites from empty archive state."""
    def load():
        return json.loads(receipt.read_text()) if receipt.exists() else {'schema_version': 1, 'deployments': []}

    state = load()
    observations = state.setdefault('observations', {}).setdefault(repository, {})
    email, password = os.environ.get('SONOS_WEB_EMAIL'), os.environ.get('SONOS_WEB_PASSWORD')
    actionable_ci = (os.environ.get('GITHUB_ACTIONS') == 'true' and
                     os.environ.get('GITHUB_REPOSITORY') == repository)

    def save():
        _save_receipt(receipt, state, repository)

    def promote(document):
        previous = next((row for row in state['deployments']
                         if row.get('repository') == repository and row['app'] == document['app']
                         and row['deployment_fingerprint'] == document['deployment_fingerprint']
                         and row['capture_id'] != document['capture_id']), None)
        if previous:
            history_path = receipt.with_name('web-capture-history.json')
            history = json.loads(history_path.read_text()) if history_path.exists() else {
                'schema_version': 1, 'repository': repository, 'captures': []}
            if not any(row['app'] == previous['app'] and row['capture_id'] == previous['capture_id']
                       for row in history['captures']):
                history['captures'].append(previous)
                history['captures'].sort(key=lambda row: (row['app'], row['captured_at']))
                atomic_json(history_path, history)
        result = _mark_published(state, document, repository)
        save()
        return result

    resolved = set()
    if upload:
        pending = [row for row in state.get('pending_captures', [])
                   if row['repository'] == repository and row['app'] in apps]
        for document in select(pending, {(row['app'], row['capture_id']): row for row in pending},
                               key=lambda row: (row['app'], row['capture_id'])):
            try:
                config = APPS[document['app']]
                captures = [item for item in document['resources'] if item.get('release_asset')]
                paths = []
                for item in captures:
                    path = destination/document['app']/document['capture_id']/item['file']
                    if not path.resolve().is_relative_to(destination.resolve()):
                        raise ValueError('retained web capture escapes its worker directory')
                    paths.append((path, item))
                series = ReleaseSeries(repository, config['release_tag'], config['title'],
                                       'Account-free web deployment capture recovery.')
                proofs = series.publish_collection(paths)
                for item in captures:
                    item.update(proofs[item['release_asset']])
                if series.errors:
                    raise RuntimeError('web publication has unreconciled release inventories: '+str(series.errors))
                promote(document)
                if capture_id == document['capture_id']:
                    resolved.add(document['app'])
            except OSError as error:
                document.update(checkpoint(document), error=str(error))
                save()
    for app in apps:
        if app in resolved:
            continue
        cleared_attention = False
        try:
            # Only unvisited URLs from interrupted captures are resumable.
            # Old HTTP failures and gated login-page chunks belong to their
            # original deployment, not to the next authenticated build.
            pending_urls = list(dict.fromkeys(url for row in state['deployments']
                if row['app'] == app and row.get('repository') == repository
                for url in row.get('pending_urls', [])))
            if app == 'controller' and email and password:
                from .web_auth import LoginRequired, capture_authenticated
                retry = observations.get(app, {}).get('auth_retry', {})
                if not due(retry) and os.environ.get('EVENT') != 'workflow_dispatch':
                    continue
                try:
                    document, metadata = capture_authenticated(
                        app, destination, capture_id, pending_urls, email, password)
                except LoginRequired as error:
                    reason = str(error)
                    observations[app] = {**observations.get(app, {}), 'status': 'needs-attention',
                                         'error': reason,
                                         'auth_retry': checkpoint(retry, negative=True)}
                    if reason in {'interactive-verification-required', 'sign-in-not-completed'}:
                        state['user_actions'] = [{
                            'service': 'Sonos web controller', 'reason': reason,
                            'action': 'Check GitHub secrets SONOS_WEB_EMAIL and SONOS_WEB_PASSWORD; '
                                      'complete any Sonos sign-in verification.'}]
                    save()
                    continue
                print(f"{app}: sign-in verified")
                cleared_attention = bool(state.get('user_actions')) or (
                    observations.get(app, {}).get('status') == 'needs-attention')
                state.pop('user_actions', None)
                observations.setdefault(app, {}).pop('auth_retry', None)
            else:
                if app == 'controller' and actionable_ci:
                    actions = [{
                        'service': 'Sonos web controller', 'reason': 'credentials-not-configured',
                        'action': 'Set GitHub Actions secrets SONOS_WEB_EMAIL and SONOS_WEB_PASSWORD.'}]
                    if state.get('user_actions') != actions:
                        state['user_actions'] = actions
                        save()
                document, metadata = capture(app, destination, capture_id,
                                             pending_urls=pending_urls)
            document['repository'] = repository
            if already_preserved(document, state['deployments'], repository):
                if cleared_attention:
                    observations[app] = {**checkpoint(observations.get(app), success=True, success_hours=1),
                                         'status': 'published'}
                    save()
                print(f"{app}: unchanged; no new release assets")
                continue
            state.setdefault('pending_captures', []).append(receipt_capture(document))
            observations[app] = {'status': 'pending', **checkpoint(observations.get(app))}
            save()
            if upload:
                upload_capture(document, metadata, repository, known=state['deployments'])
                document = promote(document)
            complete = document['public_capture_done'] and upload
            observations[app] = {**checkpoint(observations.get(app), success=complete, success_hours=1),
                                 'status': 'published' if complete else 'partial',
                                 'captured_total': document['captured_total'], 'gap_total': document['gap_total'],
                                 'pending_url_total': len(document['pending_urls'])}
            print(f"{app}: captured={document['captured_total']} gaps={document['gap_total']}")
        except OSError as error:
            observations[app] = {**checkpoint(observations.get(app)), 'status': 'partial', 'error': str(error)}
        save()
    return state


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--app", choices=[*APPS, "all"], default="all")
    parser.add_argument("--capture-dir", type=Path, default=ROOT / "artifacts/web-captures")
    parser.add_argument("--receipt", type=Path, default=ROOT / "data/apps/web-app-archive.json")
    parser.add_argument("--repo", default="BookCatKid/sonos-firmware-archive")
    parser.add_argument("--capture-id", help="fixed UTC capture ID for a resumable single-app run")
    parser.add_argument("--resume-metadata", type=Path,
                        help="upload a retained capture.json instead of crawling again")
    parser.add_argument("--upload", action="store_true")
    parser.add_argument("--probe", action="store_true", help="print lightweight JSON fingerprints only")
    args = parser.parse_args()
    apps = list(APPS) if args.app == "all" else [args.app]
    if args.capture_id and len(apps) != 1:
        parser.error("--capture-id requires --app controller or --app pro")
    if args.resume_metadata:
        document = json.loads(args.resume_metadata.read_text(encoding="utf-8"))
        if args.app != document["app"]:
            parser.error("--app must match the retained capture metadata")
        if args.capture_id:
            parser.error("--capture-id cannot change a retained capture")
        known = json.loads(args.receipt.read_text()).get('deployments', []) if args.receipt.exists() else []
        upload_capture(document, args.resume_metadata, args.repo, known=known)
        result = update_receipt(args.receipt, [document])
        print(f"{document['app']}: resumed captured={document['captured_total']} gaps={document['gap_total']}")
        return 0
    if args.probe:
        print(json.dumps({"schema_version": 1, "probes": [public_probe(app) for app in apps]}, indent=2))
        return 0
    result = archive_apps(apps, args.capture_dir, args.receipt, args.repo,
                          capture_id=args.capture_id, upload=args.upload)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
