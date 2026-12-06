import unittest
from itertools import islice
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

from sonos_firmware.frontier import _installer_root_stream, discover, protocol_roots


PROD = 'https://update-firmware.sonos.com/firmware/Prod/'
OBSERVED = [
    PROD + '73.0-11111-v15.0-observed-GA-1/update.upm',
    PROD.replace('/Prod/', '/Dev/') + '73.0-11111-v15.0-observed-RC-1/update.upm',
]
CONTEXTS = [
    {'build': '73.0-22222', 'token': 'guess'},
    {'build': '73.0-33333', 'token': 'exact', 'app_version': '15.4'},
    {'build': '75.1-44444', 'token': 'another', 'app_version': '15.9'},
]
EXACT = [
    PROD + '73.0-33333-v15.4-exact-GA-1/update.upm',
    PROD + '75.1-44444-v15.9-another-GA-1/update.upm',
]


class TestInstallerPriority(unittest.TestCase):
    def test_installer_receipts_outrank_guesses_and_are_not_requeued(self):
        state = {}
        stream = _installer_root_stream(state, CONTEXTS, OBSERVED)
        assert list(islice(stream, 2)) == EXACT
        subsequent = list(islice(_installer_root_stream(state, CONTEXTS, OBSERVED), 10))
        assert set(EXACT).isdisjoint(subsequent)
        assert any('-guess-' in url for url in subsequent)
        assert any('/Dev/' in url for url in subsequent)


    def test_priority_requires_an_observed_production_family(self):
        stream = _installer_root_stream({}, CONTEXTS, OBSERVED[1:])
        assert all(not url.startswith(PROD) for url in islice(stream, 12))

    def test_discovery_starts_receipt_leads_before_saved_backlog(self):
        backlog = PROD + '73.0-55555-v15.0-speculative-RC-1/update.upm'
        state = {'manifests': [{'url': url} for url in OBSERVED],
                 'pending_manifest_urls': [backlog]}

        class SawInitialQueue(Exception):
            pass

        with TemporaryDirectory() as directory, patch(
            'sonos_firmware.frontier.crawl_manifests', side_effect=SawInitialQueue
        ) as crawl, self.assertRaises(SawInitialQueue):
            discover(state, Path(directory), metadata_fetch=lambda: ({}, None),
                     installer_pivots=CONTEXTS)
        urls = [seed['url'] for seed in crawl.call_args.args[1]]
        n = len(protocol_roots())
        self.assertEqual(urls[n:n+3], [*EXACT, backlog])

    def test_transient_receipt_lead_resumes_ahead_of_backlog(self):
        backlog = PROD + '73.0-55555-v15.0-speculative-RC-1/update.upm'
        failures = [
            {'url': EXACT[0], 'attempted': True, 'status': 429, 'kind': 'error'},
            {'url': EXACT[1], 'attempted': True, 'status': 404, 'kind': 'not-found'},
        ]
        initial = {'manifests': [{'url': url, 'sha256': url} for url in OBSERVED],
                   'pending_manifest_urls': [backlog]}
        graph = {'manifests': [], 'candidates': [], 'failures': failures,
                 'pending_manifest_urls': [backlog], 'blocked': True}
        crawl = Mock(return_value=graph)
        with TemporaryDirectory() as directory, patch.multiple(
            'sonos_firmware.frontier', crawl_manifests=crawl,
            winding_down=lambda: True, discover_profiles=lambda metadata, *_args, **_kwargs: {
                **metadata, 'status': 'partial'},
        ):
            options = {'metadata_fetch': Mock(side_effect=RuntimeError('offline')),
                       'installer_pivots': CONTEXTS}
            state = discover(initial, Path(directory), **options)
            crawl.return_value = {**graph, 'candidates': []}
            discover(state, Path(directory), **options)
        urls = [seed['url'] for seed in crawl.call_args.args[1]]
        n = len(protocol_roots())
        self.assertEqual(urls[n:n+3], [EXACT[0], backlog, EXACT[1]])
