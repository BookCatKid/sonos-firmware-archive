"""No-network public Sonos sitemap discovery regression tests."""
import importlib.util
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from sonos_firmware.gpl_archive import HttpResult, load_json

ROOT = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location('discover_gpl_sitemaps_test', ROOT / 'scripts/gpl/discover_gpl_sitemaps.py')
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)


class SitemapTests(unittest.TestCase):

    def test_sitemap_scopes_and_schema(self):
        self.assertTrue(MODULE.allowed_sitemap('https://www.sonos.com/en-us/sitemap.xml'))
        self.assertTrue(MODULE.allowed_sitemap('https://support.sonos.com/sitemap-index.xml'))
        for url in ('http://www.sonos.com/sitemap.xml', 'https://evil.example/sitemap.xml',
                    'https://www.sonos.com/sitemap.xml?redirect=1', 'https://www.sonos.com/shop'):
            self.assertFalse(MODULE.allowed_sitemap(url))
        body = b'<sitemapindex xmlns="http://www.sitemaps.org/schemas/sitemap/0.9"><sitemap><loc>https://www.sonos.com/en/sitemap.xml</loc></sitemap></sitemapindex>'
        kind, links = MODULE.parse_xml_sitemap(body)
        self.assertEqual(kind, 'sitemapindex')
        self.assertEqual(links, ['https://www.sonos.com/en/sitemap.xml'])
        with self.assertRaises(ValueError):
            MODULE.parse_xml_sitemap(b'<html><a>gpl</a></html>')


    def test_rate_limit_on_one_host_does_not_block_independent_sitemaps(self):
        from argparse import Namespace
        support = 'https://support.sonos.com/sitemap-index.xml'
        support_extra = 'https://support.sonos.com/sitemap.xml'
        other = 'https://www.sonos.com/sitemap.xml'
        requested = []
        def fetch(url):
            requested.append(url)
            if url == support:
                return HttpResult(429, b'rate limited', 'text/plain', url)
            return HttpResult(200, b'<urlset></urlset>', 'application/xml', url)
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp)/'sitemaps.json'
            args = Namespace(output=output, seed=[support, support_extra, other],
                             recheck=False, delay=2.5)
            with patch.object(MODULE, 'get_page', side_effect=fetch), patch.object(MODULE, 'pause'):
                self.assertEqual(MODULE.scan(args), 0)
            self.assertEqual(requested, [support, other])
            report = json.loads(output.read_text())
            self.assertEqual(report['sitemaps'][other]['state'], 'verified-xml')
            self.assertEqual(report['sitemaps'][support]['state'], 'rate-limited')
            self.assertNotIn(support_extra, report['sitemaps'])

    def test_resumable_checkpoint_does_not_trust_unverified_indexes(self):
        from argparse import Namespace
        root = 'https://www.sonos.com/sitemap.xml'
        child = 'https://www.sonos.com/en/sitemap.xml'
        responses = {
            root: HttpResult(200, f'<sitemapindex><sitemap><loc>{child}</loc></sitemap></sitemapindex>'.encode(), 'application/xml', root),
            child: HttpResult(200, b'<urlset><url><loc>https://www.sonos.com/documents/gpl/22.13/gpl.html</loc></url></urlset>', 'application/xml', child),
        }
        with tempfile.TemporaryDirectory() as tmp:
            args = Namespace(output=Path(tmp) / 'site.json', seed=[root], delay=2.5, recheck=False)
            with patch.object(MODULE, 'get_page', side_effect=lambda url, **_: responses[url]), patch.object(MODULE, 'pause'):
                self.assertEqual(MODULE.scan(args), 0)
                self.assertEqual(len(load_json(args.output, {})['sitemaps']), 2)
                self.assertEqual(MODULE.scan(args), 0)
            state = json.loads(args.output.read_text())
            self.assertEqual(state['version_evidence']['22.13'], ['https://www.sonos.com/documents/gpl/22.13/gpl.html'])
            self.assertEqual(state['sitemaps'][child]['state'], 'verified-xml')
            self.assertNotIn('verified_index', state)


class SitemapPrioritizationTests(unittest.TestCase):

    def test_numeric_frontier_does_not_retry_negative_keys_or_store_its_denials(self):
        from argparse import Namespace
        from sonos_firmware.gpl_archive import candidates
        self.assertEqual(candidates({'7.2'}, evidence={'22.13': {'first-party-link'}}),
                         [{'version': '22.13', 'priority': 0, 'evidence': ['first-party-link']}])
        spec = importlib.util.spec_from_file_location('gpl_compact_discovery',
            ROOT / 'scripts/gpl/archive_gpl_direct.py')
        archive = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(archive)
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            old = {'schema_version': 1,
                   'candidates': {
                     '0.0': {'state': 'access-denied', 'reason': 'AccessDenied XML',
                             'priority': 2, 'evidence': []},
                     '1.0': {'state': 'access-denied', 'reason': 'AccessDenied XML',
                             'priority': 2, 'evidence': []},
                     '7.2': {'state': 'verified', 'priority': -1,
                             'checked_at': '2026-12-05T00:00:00+00:00',
                             'next_attempt_at': '2030-01-01T00:00:00+00:00',
                             'evidence': ['saved-gpl-index'],
                             'observed_links': [{'url': 'archived-gpl-file'}],
                             'index_snapshots': [{'sha256': 'a'*64}]}},
                   'exploration': {'policy': 'continuing-numeric-frontier',
                                   'next_ordinal': 2, 'next_saved': False}}
            (root / 'discovery.json').write_text(json.dumps(old))
            args = Namespace(output=root, recheck=False, delay=0, binary=[])
            checked_urls = []
            def response(url):
                checked_urls.append(url)
                return HttpResult(403, b'<Error><Code>AccessDenied</Code></Error>',
                                  'application/xml', url)
            with patch.object(archive, 'offline_candidates', return_value={}), \
                 patch.object(archive, 'get_page', side_effect=response), \
                 patch.object(archive, 'pause'), \
                 patch.object(archive, 'winding_down', side_effect=lambda: bool(checked_urls)):
                self.assertEqual(archive.discover(args), 0)
            first = json.loads((root / 'discovery.json').read_text())
            self.assertEqual(set(first['candidates']), {'7.2'})
            self.assertNotIn('observed_links', first['candidates']['7.2'])
            self.assertNotIn('index_snapshots', first['candidates']['7.2'])
            self.assertEqual(checked_urls, ['https://www.sonos.com/documents/gpl/0.1/gpl.html'])
            self.assertEqual(first['exploration']['next_ordinal'], 3)
            checked_urls.clear()
            with patch.object(archive, 'offline_candidates', return_value={}), \
                 patch.object(archive, 'get_page', side_effect=response), \
                 patch.object(archive, 'pause'), \
                 patch.object(archive, 'winding_down', side_effect=lambda: bool(checked_urls)):
                self.assertEqual(archive.discover(args), 0)
            second = json.loads((root / 'discovery.json').read_text())
            self.assertEqual(second['exploration']['next_ordinal'], 4)
            self.assertEqual(set(second['candidates']), {'7.2'})
            self.assertEqual(checked_urls, ['https://www.sonos.com/documents/gpl/2.0/gpl.html'])

    def test_discovery_prioritizes_live_site_evidence_without_claiming_verification(self):
        from argparse import Namespace
        spec = importlib.util.spec_from_file_location('archive_gpl_site_priority', ROOT / 'scripts/gpl/archive_gpl_direct.py')
        archive = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(archive)
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'site-evidence.json').write_text(json.dumps({
                'schema_version': 1,
                'version_evidence': {'22.13': ['https://www.sonos.com/documents/gpl/22.13/gpl.html']},
                'sitemaps': {}, 'related_pages': [],
            }))
            args = Namespace(output=root, recheck=False, delay=2.5, binary=[])
            requested = []
            def fake_get_page(url):
                requested.append(url)
                return HttpResult(403, b'<Error><Code>AccessDenied</Code></Error>', 'application/xml', url)
            with patch.object(archive, 'offline_candidates', return_value={}), \
                 patch.object(archive, 'get_page', side_effect=fake_get_page), \
                 patch.object(archive, 'pause'), \
                 patch.object(archive, 'winding_down', side_effect=lambda: len(requested) >= 1):
                self.assertEqual(archive.discover(args), 0)
            self.assertEqual(requested, ['https://www.sonos.com/documents/gpl/22.13/gpl.html'])
            self.assertEqual(archive.live_catalog(root)['releases'], {})
            discovery = json.loads((root / 'discovery.json').read_text())['candidates']['22.13']
            self.assertEqual(discovery['priority'], 0)
            self.assertEqual(discovery['state'], 'access-denied')
            self.assertEqual(discovery['evidence'], ['https://www.sonos.com/documents/gpl/22.13/gpl.html'])
            from datetime import datetime, timedelta
            self.assertGreaterEqual(datetime.fromisoformat(discovery['next_attempt_at']) -
                                    datetime.fromisoformat(discovery['checked_at']),
                                    timedelta(days=7))
