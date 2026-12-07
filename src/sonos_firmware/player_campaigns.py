"""Derive public player-package leads only from matching Sonos evidence."""
import hashlib
import re
from collections import defaultdict
from urllib.parse import urlsplit

from .source_urls import sonos_url

PUBLIC_HOSTS = {'update.sonos.com', 'update-firmware.sonos.com'}
BUILD = r'(?P<build>\d+\.\d+-\d+)'
LABEL = r'(?P<label>(?:GA|RC|SP)-\d+)'
PACKAGE = r'/(?P=build)-1-(?P<model>\d+)\.upd'
PLAYER = re.compile(r'/firmware/products/players/(?P<platform>cep\d+)/prod/' +
                    BUILD + r'-(?P<token>[A-F0-9]{16})-' + LABEL + PACKAGE)
LEGACY = re.compile(r'/firmware/Prod/' + BUILD + r'-v\d+(?:\.\d+)+-[A-Za-z0-9_]+-' + LABEL + PACKAGE)
MANIFEST_SOURCES = {'image', 'default-image', 'default-base'}


def _token(build, label):
    return hashlib.sha256(f'{build}-{label}'.encode()).hexdigest()[:16].upper()


def player_campaign_leads(rows, probes):
    """Join legacy build/label/model tuples to witnessed player platforms.

    A cohort is the same major build family and package model. Never enumerate
    unknown tokens, cross-product release labels, or construct test/Dev URLs.
    An observed URL or a successful probe is required as platform evidence.
    """
    rows = {row['url']: row for row in rows}
    witnesses = defaultdict(dict)
    legacy = []
    for url, row in rows.items():
        if not sonos_url(url):
            continue
        parsed = urlsplit(url)
        if parsed.hostname not in PUBLIC_HOSTS or parsed.query:
            continue
        observed = probes.get(url, {}).get('available') or row.get('source') in MANIFEST_SOURCES
        if match := PLAYER.fullmatch(parsed.path):
            if (observed and row.get('source') != 'derived-player-campaign'
                    and match['token'] == _token(match['build'], match['label'])
                    and (row.get('source') != 'default-base' or probes.get(url, {}).get('available'))):
                cohort = match['build'].split('.')[0], int(match['model'])
                witnesses[cohort][(parsed.hostname, match['platform'])] = url
        elif row.get('source') != 'derived-player-campaign' and (match := LEGACY.fullmatch(parsed.path)):
            if observed or row.get('source') == 'saved-archive-observation':
                legacy.append((url, match))

    leads = {}
    for parent, match in legacy:
        build, label, model = match['build'], match['label'], int(match['model'])
        filename = f'{build}-1-{model}.upd'
        for (host, platform), witness in witnesses.get((build.split('.')[0], model), {}).items():
            url = f'https://{host}/firmware/products/players/{platform}/prod/{build}-{_token(build, label)}-{label}/{filename}'
            if url not in rows:
                leads.setdefault(url, dict(url=url, version=build, package_model=model, filename=filename,
                    source='derived-player-campaign', parent_url=parent, campaign_witness=witness))
    return leads
