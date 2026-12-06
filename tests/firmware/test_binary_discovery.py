import hashlib
import io
import json
import tarfile
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import Mock, patch

from sonos_firmware.binary_discovery import discover_preserved, preserved_sources
from sonos_firmware.storage import atomic_json


class BinaryDiscoveryTests(unittest.TestCase):
    def test_historical_web_resources_are_loaded_from_verified_capture_bundles(self):
        body = b'const gpl = "/documents/gpl/27.11/gpl.html";'
        member = 'sonos-pro-20261123T000000Z/bodies/controller.js'
        capture = io.BytesIO()
        with tarfile.open(fileobj=capture, mode='w:gz') as archive:
            info = tarfile.TarInfo(member)
            info.size = len(body)
            archive.addfile(info, io.BytesIO(body))
        bundle = capture.getvalue()
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = self.source(body, 'controller.js')
            source.update(outcome='captured', file='bodies/controller.js', status=200)
            bundled = self.source(bundle, 'sonos-pro-20261123T000000Z--complete.tar.gz')
            atomic_json(root/'data/apps/web-app-archive.json', {'deployments': [{
                'app': 'pro', 'capture_id': '20261123T000050Z',
                'release_tag': 'apps-fixture', 'bundle': bundled,
                'resources': [source]
            }]})
            sources = preserved_sources(root, 'owner/repo')
            self.assertEqual(len(sources), 1)
            self.assertNotIn('member', sources[0]['sources'][0])
            self.assertEqual(sources[0]['sources'][0]['bundle'], bundled)
            acquired = []
            def acquire(record, path, repo):
                acquired.append(record['release_asset'])
                self.assertEqual(record['sha256'], bundled['sha256'])
                path.write_bytes(bundle)
            report = discover_preserved(root, root/'worker', 'owner/repo', acquire=acquire)
            self.assertEqual(acquired, [bundled['release_asset']])
            self.assertEqual(report['status'], 'ok')
            self.assertIn('27.11', report['version_evidence'])
            self.assertEqual(list((root/'worker').iterdir()), [])

    def test_corrupted_web_bundle_member_is_not_mistaken_for_preserved_bytes(self):
        body = b'/documents/gpl/19.20/'
        other = b'invalid alternate content'
        member = 'sonos-pro-20261123T000000Z/bodies/controller.js'
        capture = io.BytesIO()
        with tarfile.open(fileobj=capture, mode='w:gz') as archive:
            info = tarfile.TarInfo(member)
            info.size = len(other)
            archive.addfile(info, io.BytesIO(other))
        bundle = capture.getvalue()
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = self.source(body, 'controller.js')
            source.update(outcome='captured', file='bodies/controller.js', status=200)
            bundled = self.source(bundle, 'sonos-pro-20261123T000000Z--complete.tar.gz')
            atomic_json(root/'data/apps/web-app-archive.json', {'deployments': [{
                'app': 'pro', 'capture_id': '20261123T000000Z',
                'release_tag': 'apps-fixture', 'bundle': bundled,
                'resources': [source]
            }]})
            result = discover_preserved(root, root/'worker', 'owner/repo',
                acquire=lambda record,path,repo: path.write_bytes(bundle))
            self.assertEqual(result['status'], 'partial')
            self.assertEqual(result['pending_total'], 1)
            self.assertEqual(result['scans'], {})
            self.assertIn('lacks the recorded resource bytes', result['errors'][0]['error'])

    def test_archive_alias_is_used_even_when_only_the_binary_named_source_is_available(self):
        import tarfile
        stream = io.BytesIO()
        with tarfile.open(fileobj=stream, mode='w:xz') as archive:
            body = b'/documents/gpl/22.17/gpl.html'
            info = tarfile.TarInfo('bin/upgrade')
            info.size = len(body)
            archive.addfile(info, io.BytesIO(body))
        payload = stream.getvalue()
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            self.publish_receipts(root, [self.source(payload, 'payload.bin'), self.source(payload, 'inventory.tar.xz')])
            def acquire(source, path, repository):
                if source['release_asset'].endswith('.xz'):
                    raise FileNotFoundError('archive-named alias unavailable')
                path.write_bytes(payload)
            result = discover_preserved(root, root/'worker', 'owner/repo', acquire=acquire)
            captured = next(iter(result['scans'].values()))
            self.assertEqual(captured['format'], 'tar')
            self.assertEqual(captured['verified_source']['release_asset'], 'payload.bin')
            self.assertEqual(captured['filename'], 'inventory.tar.xz')
            self.assertIn('22.17', result['version_evidence'])

    def apk(self, version='22.17'):
        stream = io.BytesIO()
        with zipfile.ZipFile(stream, 'w', zipfile.ZIP_DEFLATED) as archive:
            archive.writestr('classes.dex', f'https://www.sonos.com/documents/gpl/{version}/gpl.html')
        return stream.getvalue()

    def source(self, body, name='controller.apk', tag='apps-fixture'):
        return {'release_asset': name, 'release_tag': tag, 'sha256': hashlib.sha256(body).hexdigest(), 'bytes': len(body)}

    def publish_receipts(self, root, rows):
        atomic_json(root/'data/apps/mobile-archive.json', {'artifacts': rows})


    def test_verified_compressed_app_evidence_is_discovered_automatically_and_not_reacquired(self):
        body = self.apk()
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = self.source(body)
            self.publish_receipts(root, [source])
            result = discover_preserved(root, root/'worker', 'owner/repo',
                acquire=lambda src, path, repo: path.write_bytes(body))
            self.assertEqual(result['status'], 'ok')
            self.assertIn('22.17', result['version_evidence'])
            self.assertEqual(result['scans'][source['sha256']]['verified_source']['sha256'], source['sha256'])
            self.assertNotIn(temporary, (root/'data/gpl/live/binary-evidence.json').read_text())
            self.assertEqual(list((root/'worker').iterdir()), [])
            acquire = Mock()
            again = discover_preserved(root, root/'worker', 'owner/repo', acquire=acquire)
            acquire.assert_not_called()
            self.assertEqual(again['attempted_this_run'], 0)

            import importlib.util
            from argparse import Namespace
            from sonos_firmware.gpl_archive import HttpResult
            script = Path(__file__).resolve().parents[2]/'scripts/gpl/archive_gpl_direct.py'
            spec = importlib.util.spec_from_file_location('automatic_binary_feedback', script)
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            args = Namespace(output=root/'data/gpl/live', binary=[], recheck=False, delay=0)
            response = HttpResult(403, b'<Error><Code>AccessDenied</Code></Error>', 'application/xml', '')
            with patch.object(module, 'offline_candidates', return_value={}), \
                 patch.object(module, 'get_page', return_value=response) as request, patch.object(module, 'pause'), \
                 patch.object(module, 'winding_down', side_effect=lambda: request.call_count >= 1):
                self.assertEqual(module.discover(args), 0)
            request.assert_called_once_with('https://www.sonos.com/documents/gpl/22.17/gpl.html')
            self.assertEqual(module.live_catalog(args.output)['releases'], {})

    def test_one_bad_capture_does_not_stop_another_and_negative_results_stay_compact(self):
        good = b'ELF fixture with no GPL URL'
        bad = self.apk()
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            first, second = self.source(bad), self.source(good, 'updater.bin')
            self.publish_receipts(root, [first, second])
            def acquire(src, path, repo):
                if src['sha256'] == first['sha256']:
                    raise FileNotFoundError('source temporarily unavailable')
                path.write_bytes(good)
            result = discover_preserved(root, root/'worker', 'owner/repo', acquire=acquire)
            self.assertEqual(result['attempted_this_run'], 2)
            self.assertEqual(result['pending_total'], 1)
            self.assertEqual(result['scans'], {})
            checkpoint = result['repositories']['owner/repo'][second['sha256']]
            self.assertEqual(set(checkpoint), {'status', 'revision', 'bytes_scanned'})
            self.assertEqual(checkpoint['status'], 'scanned')
            self.assertEqual(checkpoint['bytes_scanned'], len(good))
            import contextlib
            import importlib.util
            from argparse import Namespace
            script = Path(__file__).resolve().parents[2]/'scripts/gpl/archive_gpl_direct.py'
            spec = importlib.util.spec_from_file_location('compact_binary_reporting', script)
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            with contextlib.redirect_stdout(io.StringIO()):
                module.report(Namespace(output=root/'data/gpl/live'))
            summary = json.loads((root/'data/gpl/live/report.json').read_text())
            self.assertEqual(summary['binary_scanned_inputs'], 1)
            self.assertEqual(summary['binary_executable_text_bytes_scanned'], len(good))
            self.assertEqual(summary['binary_pending_inputs'], 1)
            acquire = Mock()
            retry = discover_preserved(root, root/'worker', 'owner/repo', acquire=acquire)
            acquire.assert_not_called()
            self.assertEqual(len(retry['errors']), 1)


    def test_scanner_cache_is_reused_when_only_acquisition_code_changes(self):
        from sonos_firmware import gpl_archive, gpl_binary_evidence
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            body = self.apk()
            asset = self.source(body)
            self.publish_receipts(root, [asset])
            scanner = hashlib.sha256(Path(gpl_binary_evidence.__file__).read_bytes() +
                                     Path(gpl_archive.__file__).read_bytes()).hexdigest()
            old_revision = 'old-acquisition-code'
            checkpoint = {'schema_version': 1, 'scans': {},
                'revisions': {old_revision: {'scanner': scanner}},
                'repositories': {'owner/repo': {asset['sha256']: {
                    'status': 'scanned', 'revision': old_revision, 'bytes_scanned': len(body)}}}}
            atomic_json(root / 'data/gpl/live/binary-evidence.json', checkpoint)
            no_network = Mock(side_effect=AssertionError('unchanged scanner should reuse scan'))
            result = discover_preserved(root, root/'work', 'owner/repo', acquire=no_network)
            self.assertEqual(result['attempted_this_run'], 0)
            self.assertEqual(result['pending_total'], 0)
            no_network.assert_not_called()
            checkpoint['revisions'][old_revision]['scanner'] = '0' * 64
            atomic_json(root / 'data/gpl/live/binary-evidence.json', checkpoint)
            result = discover_preserved(root, root/'work', 'owner/repo',
                                        acquire=lambda _, path, repo: path.write_bytes(body))
            self.assertEqual(result['attempted_this_run'], 1)

    def test_wrong_verified_source_digest_fails_as_integrity_invariant(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            self.publish_receipts(root, [self.source(self.apk(), 'controller.apk')])
            with self.assertRaisesRegex(ValueError, 'does not match its preservation receipt'):
                discover_preserved(root, root/'worker', 'owner/repo',
                    acquire=lambda src, path, repo: path.write_bytes(b'wrong'))
            self.assertFalse((root/'data/gpl/live/binary-evidence.json').exists())

    def test_all_source_aliases_are_tried_until_later_capture_succeeds(self):
        body = self.apk()
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            rows = [self.source(body, tag=str(n)) for n in range(5)]
            self.publish_receipts(root, rows)
            attempted = []
            def acquire(src, path, repo):
                attempted.append(src['release_tag'])
                if src['release_tag'] != '4':
                    raise FileNotFoundError('fixture unavailable')
                path.write_bytes(body)
            result = discover_preserved(root, root/'worker', 'owner/repo', acquire=acquire)
            self.assertEqual(attempted, ['0', '1', '2', '3', '4'])
            self.assertEqual(result['status'], 'ok')
            self.assertEqual(next(iter(result['scans'].values()))['verified_source']['release_tag'], '4')

    def test_partial_analysis_is_retained_without_any_fake_scan_ceiling(self):
        body = self.apk()
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            self.publish_receipts(root, [self.source(body)])
            acquire = lambda src, path, repo: path.write_bytes(body)
            def partial(path):
                return {'filename': path.name, 'sha256': hashlib.sha256(body).hexdigest(),
                        'complete': False, 'bytes_scanned': len(body),
                        'version_evidence': {'22.17': [{'entry': 'classes.dex', 'format': 'ascii', 'offset': 0}]},
                        'limitations': ['fixture decoder error']}
            result = discover_preserved(root, root/'worker', 'owner/repo', acquire=acquire, scan=partial)
            self.assertIn('22.17', result['version_evidence'])
            self.assertEqual(result['pending_total'], 1)
            self.assertEqual(result['status'], 'partial')
