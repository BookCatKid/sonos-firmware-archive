"""Independent installer discovery through exact replay and verified publication."""
import hashlib
import io
import importlib.util
import json
import plistlib
import struct
import tempfile
import unittest
import urllib.error
import zipfile
from datetime import timedelta
from pathlib import Path
from urllib.parse import parse_qs, urlsplit
from unittest.mock import patch

from sonos_firmware import archive_index, archive_replay, installers, releases, retry
from sonos_firmware.storage import atomic_json
from tests.apps.test_app_archive import FakeGitHub, NOW

HOST = 'update-software.sonos.com'
URL = 'https://'+HOST+'/software/Sonos.exe'


class Response(io.BytesIO):
    status = 200

    def __init__(self, url, body, headers=None):
        super().__init__(body)
        self.url, self.headers = url, headers or {}

    def geturl(self):
        return self.url


def apk(body):
    output = io.BytesIO()
    with zipfile.ZipFile(output, 'w') as archive:
        archive.writestr('AndroidManifest.xml', body)
    return output.getvalue()


def pe_installer(payload=b'', *, pe32_plus=False, signed=False):
    """Synthetic PE with a raw section, optional overlay and certificate table."""
    start, raw_start, raw_size = 64, 512, 512
    opt_size = 240 if pe32_plus else 224
    opt_start = start + 24
    binary = bytearray(raw_start + raw_size)
    binary[:2] = b'MZ'
    struct.pack_into('<I', binary, 60, start)
    struct.pack_into('<4sHH12xH', binary, start, b'PE\0\0', 0x8664 if pe32_plus else 0x14c, 1, opt_size)
    struct.pack_into('<H', binary, opt_start, 0x20b if pe32_plus else 0x10b)
    struct.pack_into('<II', binary, opt_start+opt_size+16, raw_size, raw_start)
    directory_start = opt_start + (112 if pe32_plus else 96)
    struct.pack_into('<I', binary, directory_start-4, 16)
    binary.extend(payload)
    if signed:
        binary.extend(bytes((-len(binary)) % 8))
        struct.pack_into('<II', binary, directory_start+4*8, len(binary), 16)
        binary.extend(struct.pack('<IHH8s', 16, 0x200, 2, b'test'))
    return bytes(binary)


class InstallerHistoryTests(unittest.TestCase):
    def test_current_discovery_seeds_index_search_without_any_prior_publication(self):
        atomic_json(self.root/'data/apps/desktop-discovery.json', {'candidates': [{'url': URL}]})
        with patch.object(installers, 'discover_sources', return_value={
                'status': 'ok', 'errors': [], 'artifacts': {}}) as index:
            self.run_history()
        self.assertIn(URL, index.call_args.kwargs['seed_urls'])

    def test_history_receipt_references_durable_index_instead_of_worker_discovery_file(self):
        self.add('20200101000000', pe_installer(b'historical fixture'))
        self.run_history()
        receipt = json.loads((self.root/'data/apps/desktop-archive.json').read_text())
        self.assertEqual(receipt['discovery'], 'data/apps/desktop-history-index.json')
        self.assertTrue((self.root/receipt['discovery']).is_file())
        receipt['discovery'] = '/vanished-worker/discovery.json'
        atomic_json(self.root/'data/apps/desktop-archive.json', receipt)
        self.responses.clear()
        self.run_history(now=NOW+timedelta(seconds=1))
        migrated = json.loads((self.root/'data/apps/desktop-archive.json').read_text())
        self.assertEqual(migrated['discovery'], 'data/apps/desktop-history-index.json')
        self.assertEqual(len(self.replays), 1)

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.github = FakeGitHub()
        self.rows = []
        self.responses = {}
        self.replays, self.live_requests, self.index_requests = [], [], []
        self.index_error = None
        self.live_error = None
        self.addCleanup(patch.stopall)
        # These payloads model replay transport, not executable version resources.
        patch.object(installers, 'inspect_desktop', return_value={'desktop_metadata': {'app_version': '1.0'}}).start()
        patch.object(releases, 'remote_assets', side_effect=self.github.assets).start()
        patch.object(releases.subprocess, 'run', side_effect=self.github.command).start()
        patch.object(archive_replay.urllib.request, 'build_opener', return_value=self).start()
        patch.object(installers, 'open_advertised', side_effect=self.live).start()
        patch.object(installers, 'discover_sources', side_effect=lambda previous, **kwargs:
            archive_index.discover_sources(previous, fetch=self.index,
                **{key: value for key, value in kwargs.items() if key != 'seed_urls'})).start()

    def index(self, url):
        self.index_requests.append(url)
        if self.index_error:
            raise self.index_error
        root = parse_qs(urlsplit(url).query)['url'][0]
        return [['timestamp', 'original', 'digest'], *(self.rows if root in (HOST+'/', 'sonos.com/') else [])]

    def live(self, request, **kwargs):
        self.live_requests.append(request.full_url)
        if self.live_error is not None:
            raise urllib.error.HTTPError(request.full_url, self.live_error, 'test failure', {}, None)
        return Response(request.full_url, pe_installer(b'currently served bytes'))

    def open(self, request, **kwargs):
        self.replays.append(request.full_url)
        value = self.responses[request.full_url]
        if isinstance(value, Exception):
            raise value
        if isinstance(value, tuple):
            return Response(request.full_url, *value)
        return Response(request.full_url, value)

    def add(self, timestamp, body, url=URL, headers=None):
        original = url.replace('https:', 'http:')
        capture = {'timestamp': timestamp, 'original_url': original}
        self.rows.append([timestamp, original, timestamp])
        replay = archive_replay.replay_url(url, capture, allowed=installers.official_source)
        self.responses[replay] = (body, headers) if headers else body
        return replay

    def test_sonos_controller_with_placeholder_versions_retains_verified_plist_identity(self):
        body = plistlib.dumps({
            'CFBundleIdentifier': 'com.sonos.macController',
            'CFBundleVersion': '??.??',
            'CFBundleShortVersionString': '??',
        })
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary)/'archived-macos-installer.zip'
            with zipfile.ZipFile(path,'w') as archive:
                archive.writestr('Sonos/Sonos S1 Controller.app/Contents/Info.plist',body)
            decoded = installers._inspect_desktop(path)['desktop_metadata']
        self.assertEqual(decoded['bundle_id'],'com.sonos.macController')
        self.assertEqual(decoded['bundle_version'],None)
        self.assertNotIn('app_version',decoded)
        self.assertEqual(decoded['plist_sha256'],__import__('hashlib').sha256(body).hexdigest())

    def test_preserved_campaign_installer_yields_a_pivot_context(self):
        campaign = 'https://'+HOST+'/software/tok3n/Sonos_90.0-67171.dmg'
        self.add('20200101000000', b'dmg campaign fixture'+b'koly'+bytes(508), campaign)
        with patch.object(installers, 'inspect_desktop',
                          return_value={'desktop_metadata': {'app_version': '17.2.0'}}) as inspect:
            self.run_history()
        inspect.assert_called()
        artifact = next(row for row in self.receipt()['artifacts'] if campaign in row['source_urls'])
        contexts = installers.installer_pivot_contexts(artifact)
        self.assertEqual(installers.pivotable(artifact), True)
        self.assertEqual({(context['build'], context['app_version'], context['token']) for context in contexts},
                         {('90.0-67171', '17.2', 'tok3n'), ('90.0-67171', '17.2.0', 'tok3n')})


    def run_history(self, kind='desktop', now=NOW, **kwargs):
        with patch.object(retry, '_now', return_value=now):
            return installers.archive_history(self.root, self.root/'worker', 'owner/archive', kind, **kwargs)

    def receipt(self, kind='desktop'):
        return json.loads((self.root/f'data/apps/{kind}-archive.json').read_text())

    def test_truncated_http_200_dmg_does_not_publish_as_complete_installer(self):
        campaign = 'https://'+HOST+'/software/tok3n/Sonos_90.0-67171.dmg'
        self.add('20200101000000', b'\x78\xda' + bytes(1024*1024-2), campaign,
                 headers={'Content-Type': 'application/octet-stream',
                          'Content-Length': str(1024*1024)})
        result = self.run_history()
        self.assertEqual(result['artifact_total'], 0)
        self.assertEqual(len(self.github.uploads), 0)
        self.assertTrue(any('UDIF trailer' in gap.get('reason','') for gap in self.receipt()['gaps']))
        self.assertEqual(result['status'], 'partial')

    def test_truncated_http_200_exe_with_version_metadata_does_not_publish(self):
        first_megabyte = 1024*1024
        full = pe_installer(bytes(first_megabyte), signed=True)
        self.add('20200101000000', full[:first_megabyte], headers={
            'Content-Type': 'application/octet-stream', 'Content-Length': str(first_megabyte)})
        self.add('20210101000000', full)
        result = self.run_history()
        self.assertEqual(result['artifact_total'], 1)
        self.assertEqual([row[3] for row in self.github.uploads], [full])
        self.assertTrue(any('certificate table' in gap.get('reason','') for gap in self.receipt()['gaps']))

    def test_pe32_plus_truncated_section_fails_but_complete_unsigned_installer_passes(self):
        full = pe_installer(pe32_plus=True)
        self.add('20200101000000', full[:-1])
        self.add('20210101000000', full)
        result = self.run_history()
        self.assertEqual(result['artifact_total'], 1)
        self.assertEqual([row[3] for row in self.github.uploads], [full])
        self.assertTrue(any('section' in gap.get('reason','') for gap in self.receipt()['gaps']))

    def test_empty_archive_replays_every_variant_even_when_live_url_still_works(self):
        self.add('20200101000000', pe_installer(b'older installer'))
        self.add('20210101000000', pe_installer(b'newer installer'))
        self.assertEqual(self.github.releases, {})
        result = self.run_history()
        self.assertEqual(result['status'], 'ok')
        self.assertEqual(result['artifact_total'], 2)
        self.assertEqual(self.live_requests, [])
        self.assertEqual(len(self.github.uploads), 2)
        self.assertEqual({row[3] for row in self.github.uploads}, {pe_installer(b'older installer'), pe_installer(b'newer installer')})
        self.assertTrue(all(row['sha256'] in row['release_asset'] for row in self.receipt()['artifacts']))
        self.assertTrue(all(row['acquisitions'][0]['archive_capture']['original_url'].startswith('http:')
                            for row in self.receipt()['artifacts']))

    def test_versioned_live_installer_supersedes_historical_replay(self):
        url = 'https://'+HOST+'/software/release/Sonos_57.21-50280.exe'
        self.add('20200101000000', pe_installer(signed=True)[:-1], url)
        self.add('20210101000000', pe_installer(b'other snapshot'), url)
        result = self.run_history()
        self.assertEqual(result['artifact_total'], 1)
        self.assertEqual(result['status'], 'ok')
        self.assertEqual(self.replays, [])
        self.assertEqual(self.live_requests, [url])
        self.assertEqual([row[3] for row in self.github.uploads], [pe_installer(b'currently served bytes')])
        self.assertEqual(self.receipt()['artifacts'][0]['fetched_from'], url)
        self.run_history(now=NOW+timedelta(days=1))
        self.assertEqual(self.replays, [])
        self.assertEqual(self.live_requests, [url])

    def test_legacy_direct_receipt_remains_covered_after_replay_updates_artifact_url(self):
        url = 'https://'+HOST+'/software/release/Sonos_57.21-50280.exe'
        replay = self.add('20200101000000', pe_installer(b'historical'), url)
        self.run_history()
        receipt = self.receipt()
        receipt['artifacts'][0]['fetched_from'] = replay
        observations = receipt['source_observations']['owner/archive']
        observations[url].pop('fetched_from')
        del observations[next(key for key in observations if key.startswith('wayback:'))]
        atomic_json(self.root/'data/apps/desktop-archive.json', receipt)
        result = self.run_history(now=NOW+timedelta(days=1))
        self.assertEqual(result['status'], 'ok')
        self.assertEqual(self.replays, [])
        self.assertEqual(self.live_requests, [url])

    def test_versioned_installer_missing_at_sonos_can_use_wayback(self):
        url = 'https://'+HOST+'/software/release/Sonos_57.21-50280.exe'
        replay = self.add('20200101000000', pe_installer(b'historical'), url)
        self.live_error = 404
        result = self.run_history()
        self.assertEqual(result['artifact_total'], 1)
        self.assertEqual(result['status'], 'ok')
        self.assertEqual(self.live_requests, [url])
        self.assertEqual(self.replays, [replay])
        self.assertEqual(self.receipt()['artifacts'][0]['fetched_from'], replay)

    def test_clears_only_covered_replay_gaps_when_sonos_returns(self):
        url = 'https://'+HOST+'/software/release/Sonos_57.21-50280.exe'
        replay = self.add('20200101000000', pe_installer(signed=True)[:-1], url)
        self.live_error = 404
        self.assertTrue(self.run_history()['errors'])
        self.live_error = None
        self.assertEqual(self.run_history(now=NOW+timedelta(days=8))['status'], 'ok')
        self.assertEqual(self.replays, [replay])
        self.assertEqual(self.receipt()['gaps'], [])

    def test_versioned_installer_waits_for_live_publication_instead_of_replaying(self):
        url = 'https://'+HOST+'/software/release/Sonos_57.21-50280.exe'
        self.add('20200101000000', pe_installer(b'historical'), url)
        self.github.lose_upload_response = True
        self.assertTrue(self.run_history()['errors'])
        self.assertEqual(self.replays, [])
        self.assertEqual(self.run_history(now=NOW+timedelta(hours=2))['artifact_total'], 1)
        self.assertEqual(self.replays, [])
        self.assertEqual(self.live_requests, [url])

    def test_distinct_expected_checksum_can_still_use_a_versioned_replay(self):
        url = 'https://'+HOST+'/software/release/Sonos_57.21-50280.exe'
        body = pe_installer(b'separately documented historical rewrite')
        replay = self.add('20200101000000', body, url)
        root, discovery = self.root, self.root/'local-discovery.json'
        capture = {'timestamp': '20200101000000', 'original_url': url.replace('https:', 'http:')}
        atomic_json(discovery, {'status': 'ok', 'candidates': [{
            **installers._candidate(url, 'desktop'), 'acquisition_id': 'historical-checksum',
            'archive_capture': capture, 'expected_sha256': hashlib.sha256(body).hexdigest()
        }]})
        result = installers.preserve(installers.source(), discovery, root/'receipt.json',
                                     'owner/archive', root=root)
        self.assertEqual(result['artifact_total'], 2)
        self.assertEqual(self.live_requests, [url])
        self.assertEqual(self.replays, [replay])
        self.assertEqual({row[3] for row in self.github.uploads}, {body, pe_installer(b'currently served bytes')})

    def test_lost_upload_response_recovers_without_replay_or_worker_payload(self):
        self.add('20200101000000', pe_installer(b'older installer'))
        self.github.lose_upload_response = True
        self.assertEqual(self.run_history()['artifact_total'], 0)
        self.responses.clear()
        self.rows.clear()
        result = self.run_history(now=NOW+timedelta(hours=2))
        self.assertEqual(result['status'], 'ok')
        self.assertEqual(result['artifact_total'], 1)
        self.assertEqual(len(self.replays), 1)
        self.assertFalse(list(self.root.rglob('*.exe')))


    def test_wayback_apk_crawler_truncation_is_recorded_before_a_payload_download(self):
        url = 'https://update-software.sonos.com/software/android/acr/SonosAndroidController1305.apk'
        replay = self.add('20210422173744', b'not a complete archive', url, headers={
            'Content-Type': 'application/vnd.android.package-archive',
            'Content-Length': '1048576',
            'X-Archive-Orig-Content-Length': '1048576',
            'X-Archive-Orig-X-Crawler-Content-Length': '97181982',
            'Memento-Datetime': 'Thu, 22 Apr 2021 17:37:44 GMT',
        })
        result = self.run_history('mobile')
        self.assertEqual(result['artifact_total'], 0)
        self.assertEqual(self.github.uploads, [])
        self.assertIn(replay, self.replays)
        failures = self.receipt('mobile')['gaps']
        self.assertEqual(len(failures), 1)
        self.assertEqual(failures[0]['url'], url)
        self.assertIn('Wayback capture is truncated', failures[0]['reason'])
        self.assertEqual(result['status'], 'partial')
        self.run_history('mobile', now=NOW+timedelta(days=6))
        self.assertEqual(self.replays.count(replay), 1)
        self.assertEqual(self.receipt('mobile')['gaps'], failures)
        self.run_history('mobile', now=NOW+timedelta(days=7))
        self.assertEqual(self.replays.count(replay), 2)

    def test_mobile_capture_variants_share_the_same_publisher_and_validate_zip(self):
        url = URL.replace('.exe', '.apk')
        self.add('20200101000000', apk(b'old manifest'), url)
        self.add('20210101000000', apk(b'new manifest'), url)
        with patch('sonos_firmware.apk.inspect_official', return_value={'verified': True, 'package': 'fixture.app'}), \
             patch.object(installers.shutil, 'which', return_value='/fixture/java'):
            result = self.run_history('mobile')
        self.assertEqual(result['status'], 'ok')
        self.assertEqual(result['artifact_total'], 2)
        saved = json.loads((self.root/'data/apps/mobile-archive.json').read_text())
        self.assertTrue(all(row['verification']['verified'] for row in saved['artifacts']))
        self.assertEqual({row[1] for row in self.github.uploads}, {'apps-fireos-s2'})
        self.assertEqual(self.live_requests, [])


    def test_indexed_urls_feed_live_discovery_and_desktop_sibling_inference(self):
        import sys
        for kind, suffix in (('desktop', 'exe'), ('mobile', 'apk')):
            with self.subTest(kind=kind):
                url = URL.rsplit('.', 1)[0]+'.'+suffix
                index_path = self.root/f'data/apps/{kind}-history-index.json'
                atomic_json(index_path, {'artifacts': {url: {'captures': {}}}})
                script = Path(__file__).resolve().parents[2]/f'scripts/apps/discover_{kind}_installers.py'
                spec = importlib.util.spec_from_file_location('indexed_'+kind, script)
                module = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(module)
                output = index_path.with_name(kind+'-discovery.json')
                with patch.object(sys, 'argv', ['discover', '--output', str(output), '--archive-root', str(self.root)]), \
                     patch('sonos_firmware.installers.probe_installer', side_effect=lambda row: {**row, 'http_status': 200}):
                    if kind == 'desktop':
                        with patch.object(module, 'winget_candidates'), patch.object(module, 'winget_history', return_value={'status': 'ok', 'pending_total': 0, 'errors': []}), patch.object(module, 'homebrew_candidates'), \
                             patch.object(module, 'check_direct_redirects', return_value=[]):
                            module.main()
                    else:
                        with patch.object(module, 'resolve_latest_redirect', return_value={}):
                            module.main()
                urls = {row['url'] for row in json.loads(output.read_text())['candidates']}
                self.assertIn(url, urls)
                if kind == 'desktop':
                    self.assertIn(url.rsplit('.', 1)[0]+'.dmg', urls)
