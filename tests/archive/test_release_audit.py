"""Release auditing follows configured targets and verified publication state."""
import importlib.util
import io
import tarfile
import json
import tempfile
import unittest
import hashlib
import subprocess
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from sonos_firmware.storage import atomic_json
from sonos_firmware.firmware_archive import reconcile_documents, document_name, register_document

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location('release_audit', ROOT/'scripts/archive/audit_release_assets.py')
audit = importlib.util.module_from_spec(spec)
spec.loader.exec_module(audit)


def asset(name='source.bin', **extra):
    return {'release_tag': 'fixture', 'release_asset': name, 'sha256': 'a'*64, 'bytes': 10,
            'repository': 'owner/archive', **extra}


class ReleaseAuditTests(unittest.TestCase):
    def test_legacy_web_captures_use_standalone_or_verified_bundle_evidence(self):
        body = b'preserved historical web JavaScript'
        other = b'published standalone stylesheet'
        def resource(name, contents):
            return {'status': 200, 'outcome': 'captured', 'requested_url': 'https://pro.sonos.com/'+name,
                    'file': name, 'release_tag': 'apps-web-pro', 'release_asset': name,
                    'sha256': hashlib.sha256(contents).hexdigest(), 'bytes': len(contents)}
        bundled = resource('one.js', body)
        standalone = resource('two.css', other)
        capture = {'app': 'pro', 'resources': [bundled, standalone]}
        def bundle_bytes(with_body=True):
            stream = io.BytesIO()
            with tarfile.open(fileobj=stream, mode='w:gz') as archive:
                files = {'capture/capture.json': json.dumps(capture).encode()}
                if with_body:
                    files['capture/bodies/one.js'] = body
                for name, contents in files.items():
                    member = tarfile.TarInfo(name)
                    member.size = len(contents)
                    archive.addfile(member, io.BytesIO(contents))
            return stream.getvalue()
        payload = bundle_bytes()
        tag, name = 'apps-web-pro', 'sonos-pro-fixture--complete.tar.gz'
        bundle = {'release_tag': tag, 'release_asset': name,
                  'sha256': hashlib.sha256(payload).hexdigest(), 'bytes': len(payload)}
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            atomic_json(root/'data/apps/web-app-archive.json',
                        {'deployments': [{**capture, 'release_tag': tag, 'bundle': bundle}]})
            assets = {(tag, name): {'sha256': bundle['sha256'], 'bytes': bundle['bytes']},
                      (tag, 'two.css'): {'sha256': standalone['sha256'], 'bytes': standalone['bytes']}}
            expected = audit.recorded_assets(root, 'owner/archive')
            self.assertIn((tag, name), expected)
            self.assertNotIn((tag, 'one.js'), expected)
            self.assertNotIn((tag, 'two.css'), expected)
            def download(repository, release_tag, asset_name, destination):
                self.assertEqual((repository, release_tag, asset_name),
                                 ('owner/archive', tag, name))
                (destination/asset_name).write_bytes(payload)
            embedded, missing = audit.reconcile_legacy_web_assets(
                root, 'owner/archive', expected, assets, download=download)
            self.assertEqual(missing, [])
            self.assertEqual([x['release_asset'] for x in embedded], ['one.js'])
            self.assertEqual(embedded[0]['bundle_sha256'], bundle['sha256'])
            self.assertIn((tag, 'two.css'), expected)
            self.assertNotIn((tag, 'one.js'), expected)
            output = root/'data/platform/audits/release-assets.json'
            with patch.object(audit, '__file__', str(root/'scripts/archive/audit_release_assets.py')), \
                 patch.object(audit, 'github_assets', return_value=(1, assets)), \
                 patch.object(audit, '_download_bundle', side_effect=download), \
                 patch('sys.argv', ['audit', '--repo', 'owner/archive', '--output', str(output)]):
                self.assertEqual(audit.main(), 0)
            report = json.loads(output.read_text())
            self.assertEqual(report['bundled_only_total'], 1)
            self.assertEqual(report['missing_total'], 0)
            self.assertEqual(report['status'], 'ok')

            # A damaged payload cannot supply proof, even with a matching
            # release asset name and a plausible legacy resource receipt.
            damaged = bundle_bytes(with_body=False)
            missing_bundle = {**bundle, 'sha256': hashlib.sha256(damaged).hexdigest(),
                              'bytes': len(damaged)}
            atomic_json(root/'data/apps/web-app-archive.json',
                        {'deployments': [{**capture, 'release_tag': tag, 'bundle': missing_bundle}]})
            assets[(tag, name)] = {'sha256': missing_bundle['sha256'], 'bytes': missing_bundle['bytes']}
            def broken(repository, release_tag, asset_name, destination):
                (destination/asset_name).write_bytes(damaged)
            still_expected = audit.recorded_assets(root, 'owner/archive')
            embedded, missing = audit.reconcile_legacy_web_assets(
                root, 'owner/archive', still_expected, assets, download=broken)
            self.assertEqual(embedded, [])
            self.assertEqual([x['release_asset'] for x in missing], ['one.js'])
            with patch.object(audit, '__file__', str(root/'scripts/archive/audit_release_assets.py')), \
                 patch.object(audit, 'github_assets', return_value=(1, assets)), \
                 patch.object(audit, '_download_bundle', side_effect=broken), \
                 patch('sys.argv', ['audit', '--repo', 'owner/archive', '--output', str(output)]):
                self.assertEqual(audit.main(), 0)
            report = json.loads(output.read_text())
            self.assertEqual(report['missing_total'], 1)
            self.assertEqual(report['status'], 'partial')

    def test_orphaned_published_web_bundle_recovers_its_missing_receipt(self):
        body = b'archive output with verified provenance'
        app, capture_id, tag = 'pro', '20261201T120000Z', 'apps-web-pro'
        name = f'sonos-{app}-{capture_id}--legacy--complete.tar.gz'
        resource = {'outcome': 'captured', 'requested_url': 'https://pro.sonos.com/app.js',
                    'file': 'bodies/app.js', 'sha256': hashlib.sha256(body).hexdigest(),
                    'bytes': len(body)}
        def archive_bytes(payload):
            stream = io.BytesIO()
            with tarfile.open(fileobj=stream, mode='w:gz') as tar:
                contents = {f'sonos-{app}-{capture_id}/capture.json': json.dumps({
                    'app': app, 'capture_id': capture_id, 'release_tag': tag,
                    'resource_total': 1, 'resources': [resource]}).encode(),
                    f'sonos-{app}-{capture_id}/bodies/app.js': payload}
                for member_name, data in contents.items():
                    member = tarfile.TarInfo(member_name)
                    member.size = len(data)
                    tar.addfile(member, io.BytesIO(data))
            return stream.getvalue()
        good, broken = archive_bytes(body), archive_bytes(b'damaged')
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            receipt = root/'data/apps/web-app-archive.json'
            atomic_json(receipt, {'deployments': []})
            def download(data):
                def fetch(repository, release_tag, asset_name, destination):
                    self.assertEqual((repository, release_tag, asset_name),
                                     ('owner/archive', tag, name))
                    (destination/name).write_bytes(data)
                return fetch
            for payload, count in ((broken, 0), (good, 1)):
                actual = {(tag, name): {'bytes': len(payload),
                                        'sha256': hashlib.sha256(payload).hexdigest()}}
                recovered = audit.recover_orphaned_web_bundles(
                    'owner/archive', {}, actual, download=download(payload))
                self.assertEqual(len(recovered), count)
                self.assertEqual(json.loads(receipt.read_text()), {'deployments': []})
            output = root/'data/platform/audits/release-assets.json'
            atomic_json(output, {'recovered_web_bundles': recovered})
            expected = audit.recorded_assets(root, 'owner/archive')
            self.assertEqual(expected[(tag, name)]['sha256'], hashlib.sha256(good).hexdigest())
            self.assertEqual(audit.recover_orphaned_web_bundles(
                'owner/archive', expected, actual,
                download=lambda *_: self.fail('valid receipt must not refetch')), [])
            with patch.object(audit, '__file__', str(root/'scripts/archive/audit_release_assets.py')), \
                 patch.object(audit, 'github_assets', return_value=(1, actual)), \
                 patch('sys.argv', ['audit', '--repo', 'owner/archive', '--output', str(output)]):
                self.assertEqual(audit.main(), 0)
                self.assertEqual(audit.main(), 0)
            self.assertEqual(json.loads(output.read_text())['recovered_web_bundle_total'], 1)
            self.assertEqual(json.loads(receipt.read_text()), {'deployments': []})

    def test_github_installation_rate_limit_is_a_retryable_audit_outage(self):
        for stderr in ('gh: API rate limit exceeded for installation (HTTP 403)',
                       'gh: secondary rate limit (HTTP 429)',
                       'gh: upstream unavailable (HTTP 503)'):
            with self.subTest(stderr=stderr), patch.object(audit.subprocess, 'run',
                return_value=subprocess.CompletedProcess(['gh'], 1, '', stderr)):
                with self.assertRaises(audit.ReleaseAuditUnavailable):
                    audit.github_assets('owner/archive')
        with patch.object(audit.subprocess, 'run',
            return_value=subprocess.CompletedProcess(['gh'], 1, '', 'gh: Bad credentials (HTTP 401)')):
            with self.assertRaises(subprocess.CalledProcessError):
                audit.github_assets('owner/archive')

    def test_deferred_audit_preserves_previous_proofs_without_claiming_new_check(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            output = root/'data/platform/audits/release-assets.json'
            checked = '2026-12-05T19:00:00+00:00'
            proof = {**asset('previous.bin'), 'status': 'verified'}
            atomic_json(output, {'schema_version': 1, 'repository': 'owner/archive',
                                'checked': checked, 'status': 'ok', 'missing_total': 0,
                                'recovered_web_bundles': [proof]})
            with patch.object(audit, '__file__', str(root/'scripts/archive/audit_release_assets.py')), \
                 patch.object(audit, 'github_assets',
                     side_effect=audit.ReleaseAuditUnavailable('GitHub installation quota exhausted')), \
                 patch('sys.argv', ['audit', '--repo', 'owner/archive', '--output', str(output)]):
                self.assertEqual(audit.main(), 0)
                self.assertEqual(audit.main(), 0)
            deferred = json.loads(output.read_text())
            self.assertEqual(deferred['status'], 'partial')
            self.assertEqual(deferred['checked'], checked)
            self.assertEqual(deferred['recovered_web_bundles'], [proof])
            self.assertEqual(deferred['source_error']['source'], 'github-releases')
            self.assertIn('deferred_at', deferred)
            with patch.object(audit, '__file__', str(root/'scripts/archive/audit_release_assets.py')), \
                 patch.object(audit, 'github_assets', return_value=(1, {('fixture', 'previous.bin'): {
                     'bytes': 10, 'sha256': 'a'*64}})), \
                 patch('sys.argv', ['audit', '--repo', 'owner/archive', '--output', str(output)]):
                self.assertEqual(audit.main(), 0)
            resumed = json.loads(output.read_text())
            self.assertEqual(resumed['status'], 'ok')
            self.assertEqual(resumed['missing_total'], 0)
            self.assertEqual(resumed['recovered_web_bundles'], [proof])
            self.assertNotIn('source_error', resumed)

    def test_pending_capture_journals_are_not_published_asset_claims(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            atomic_json(root/'data/apps/archive.json', {'artifacts': [asset()],
                'pending_captures': [{'artifact': asset('pending.bin')}],
                'unpublished_captures': [asset('unpublished.bin')],
                'observations': {'source': {'pending_publication': asset('interrupted.bin')}}})
            self.assertEqual(set(audit.recorded_assets(root)), {('fixture', 'source.bin')})


    def test_selected_repository_does_not_inherit_another_repositories_publications(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            atomic_json(root/'data/apps/archive.json', {'artifacts': [asset('other.bin', repository='other/archive'),
                asset('current.bin'), asset('legacy-url.bin', repository=None,
                    release_url='https://github.com/other/archive/releases/download/fixture/legacy-url.bin')]})
            self.assertEqual(set(audit.recorded_assets(root, 'owner/archive')), {('fixture', 'current.bin')})

    def test_conflicting_claims_are_reported_instead_of_overwriting_each_other(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            atomic_json(root/'data/apps/one.json', {'artifacts': [asset()]})
            atomic_json(root/'data/apps/two.json', {'artifacts': [asset(sha256='b'*64)]})
            with self.assertRaisesRegex(ValueError, 'conflicting'):
                audit.recorded_assets(root)


class DocumentRecoveryTests(unittest.TestCase):
    source = 'https://update.sonos.com/software/old-page.html'

    def publication(self, body, *, source=None):
        digest = hashlib.sha256(body).hexdigest()
        name = document_name({'url': source or self.source, 'sha256': digest, 'document_type': 'landing-page'})
        tag = 'manifest-snapshots-2026-01-01'
        return {(tag, name): {'bytes': len(body), 'sha256': digest,
            'url': 'https://github.com/owner/archive/releases/download/'+tag+'/'+name}}

    def recover(self, root, assets, fetch, **options):
        return reconcile_documents(root, 'owner/archive', assets, root/'worker', fetch=fetch, **options)

    def seed(self, root, assets, source):
        (tag, name), row = next(iter(assets.items()))
        proof = {'status': 'verified', 'repository': 'owner/archive', 'release_tag': tag,
                 'release_asset': name, 'release_url': row['url'], 'sha256': row['sha256'], 'bytes': row['bytes']}
        register_document(root/'data/catalog.json', {'url': source, 'sha256': row['sha256'],
                          'bytes': row['bytes'], 'document_type': 'landing-page'}, proof)

    def run_normal_audit(self, root, assets, bodies):
        from types import SimpleNamespace
        output = root/'data/platform/audits/release-assets.json'
        def recover(*args, **kwargs):
            return reconcile_documents(*args, **kwargs,
                fetch=lambda capture, path, repo: path.write_bytes(bodies[capture['sha256']]))
        # Stub only this script's environment lookup; the real process remains
        # outside CI and all acquisition uses generated fixture bytes.
        with patch.object(audit, '__file__', str(root/'scripts/archive/audit_release_assets.py')), \
             patch.object(audit, 'os', SimpleNamespace(environ={'GITHUB_ACTIONS': 'true'})), \
             patch.object(audit, 'github_assets', return_value=(len({key[0] for key in assets}), assets)), \
             patch('sonos_firmware.firmware_archive.reconcile_documents', side_effect=recover), \
             patch('sys.argv', ['audit', '--repo', 'owner/archive', '--output', str(output), '--recover-documents']):
            self.assertEqual(audit.main(), 0)
        return json.loads(output.read_text())

    def test_main_recovers_each_origin_even_when_the_body_was_already_preserved(self):
        other = self.source.replace('old-page', 'alternate-page')
        body = ('<a href="'+self.source+'">one</a><a href="'+other+'">two</a>').encode()
        first, second = self.publication(body), self.publication(body, source=other)
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            self.seed(root, first, self.source)
            report = self.run_normal_audit(root, {**first, **second}, {hashlib.sha256(body).hexdigest(): body})
            records = json.loads((root/'data/catalog.json').read_text())['source_documents']
            self.assertEqual({row['source_url'] for row in records}, {self.source, other})
            self.assertEqual(report['recorded_asset_total'], 2)
            self.assertEqual(report['document_recovery']['pending'], 0)
            self.assertEqual(report['status'], 'ok')


    def test_recovery_binds_published_bytes_to_an_observed_origin(self):
        body = b'<html>an earlier capture</html>'
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            atomic_json(root/'data/discovery/firmware-frontier.json', {'documents': [{'url': self.source}]})
            result = self.recover(root, self.publication(body), lambda capture, path, repo: path.write_bytes(body))
            record = json.loads((root/'data/catalog.json').read_text())['source_documents'][0]
            self.assertEqual(record['source_url'], self.source)
            self.assertEqual(record['publication']['sha256'], hashlib.sha256(body).hexdigest())
            self.assertEqual(record['publication']['repository'], 'owner/archive')
            self.assertEqual(result['status'], 'ok')
            self.assertEqual(result['pending'], 0)


    def test_manifest_origin_can_be_restored_from_its_native_payload_references(self):
        source = 'https://update.sonos.com/firmware/old/update.upm'
        body = (b'<update_manifest version="1.1" system_version="1.2-3"><image model="17" version="1.2-3">'
                b'https://update.sonos.com/firmware/old/1.2-3-1-17.upd?opaque=part/path</image></update_manifest>')
        digest = hashlib.sha256(body).hexdigest()
        name = document_name({'url': source, 'sha256': digest})
        assets = {('manifest-snapshots-2026-01-01', name): {'sha256': digest, 'bytes': len(body),
                  'url': 'https://github.com/owner/archive/releases/download/fixture/'+name}}
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            self.recover(root, assets, lambda capture, path, repo: path.write_bytes(body))
            record = json.loads((root/'data/catalog.json').read_text())['source_manifests'][0]
            self.assertEqual(record['source_url'], source)
            self.assertEqual(record['version'], '1.2-3')


    def test_orphan_body_can_identify_its_origin_without_a_prepared_catalog(self):
        body = ('<link rel="canonical" href="'+self.source+'">').encode()
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            result = self.recover(root, self.publication(body), lambda capture, path, repo: path.write_bytes(body))
            self.assertEqual(result['recovered'][0]['source_url'], self.source)
            self.assertIn(next(iter(self.publication(body))), audit.recorded_assets(root, 'owner/archive'))

    def test_unknown_origins_remain_unrecorded_and_retry_without_busy_looping(self):
        from sonos_firmware import retry
        from tests.apps.test_app_archive import NOW
        from unittest.mock import Mock
        body = b'<html>no origin metadata survived</html>'
        with tempfile.TemporaryDirectory() as directory, patch.object(retry, '_now', return_value=NOW):
            root = Path(directory)
            fetch = Mock(side_effect=lambda capture, path, repo: path.write_bytes(body))
            first = self.recover(root, self.publication(body), fetch)
            second = self.recover(root, self.publication(body), fetch, previous=first)
            self.assertEqual(fetch.call_count, 1)
            self.assertFalse((root/'data/catalog.json').exists())
            self.assertEqual(first['pending'], 1)
            self.assertEqual(second['status'], 'partial')
            self.assertEqual(next(iter(second['observations'].values()))['state'], 'origin-unresolved')

    def test_changed_bytes_and_external_origins_are_not_promoted(self):
        body = b'<html>original</html>'
        for changed in (True, False):
            with self.subTest(changed=changed), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                source = self.source if changed else 'https://github.com/example/manifests/page.html'
                original = body if changed else ('<a href="'+source+'">mirror</a>').encode()
                received = b'<html>modified</html>' if changed else original
                result = self.recover(root, self.publication(original, source=source),
                                      lambda capture, path, repo, content=received: path.write_bytes(content))
                self.assertFalse((root/'data/catalog.json').exists())
                self.assertEqual(result['status'], 'partial' if changed else 'ok')
                self.assertEqual(result['recovered'], [])
                if not changed:
                    observation = next(iter(result['observations'].values()))
                    self.assertEqual(observation['state'], 'external-origin')
                    self.assertEqual(observation['origin_host'], 'github.com')
                    self.assertNotIn('source_url', observation)


    def test_verified_foreign_publications_are_accounted_without_becoming_sonos_receipts(self):
        source = 'https://outside.test/reference.html'
        body = ('<a href="'+source+'">reference</a>').encode()
        assets = self.publication(body, source=source)
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            first = self.run_normal_audit(root, assets, {hashlib.sha256(body).hexdigest(): body})
            second = self.run_normal_audit(root, assets, {hashlib.sha256(body).hexdigest(): body})
            for report in (first, second):
                self.assertEqual(report['external_origin_extra_total'], 1)
                self.assertEqual(report['unexplained_extra_total'], 0)
                self.assertEqual(report['recorded_asset_total'], 0)
                self.assertEqual(report['status'], 'ok')
                self.assertEqual(report['document_recovery']['pending'], 0)
            self.assertFalse((root/'data/catalog.json').exists())
            self.assertEqual(audit.recorded_assets(root, 'owner/archive'), {})


    def test_history_lookup_failures_remain_deferred_then_resume_without_false_completion(self):
        from sonos_firmware import firmware_archive, retry
        now = datetime(2026, 1, 1, tzinfo=timezone.utc)
        revision = 'a'*40
        identity = hashlib.sha256(self.source.encode()).hexdigest()
        history = {}
        log = revision+' 123\n'
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            args = (root, [Path('data/catalog.json')], {identity: None}, history)
            with patch.object(retry, '_now', return_value=now), patch.object(
                    firmware_archive.subprocess, 'check_output', side_effect=[log, subprocess.TimeoutExpired('git', 30)]):
                firmware_archive._historical_origins(*args)
            self.assertEqual(history['status'], 'unavailable')
            self.assertIn(revision, history['retries'])
            with patch.object(retry, '_now', return_value=now), patch.object(
                    firmware_archive.subprocess, 'check_output', return_value=log) as command:
                firmware_archive._historical_origins(*args)
            self.assertEqual(command.call_count, 1)
            self.assertEqual(history['status'], 'deferred')
            with patch.object(retry, '_now', return_value=now+timedelta(hours=2)), patch.object(
                    firmware_archive.subprocess, 'check_output', side_effect=[log, '+"url": '+json.dumps(self.source)]):
                firmware_archive._historical_origins(*args)
            self.assertEqual(history['status'], 'searched')
            self.assertEqual(history['matches'][identity]['url'], self.source)
            self.assertEqual(history['retries'], {})


    def test_interruption_keeps_successful_receipts_in_the_normal_catalog(self):
        bodies = [('<!-- source --><a href="'+self.source+str(i)+'">link</a>').encode() for i in range(2)]
        assets = {}
        payloads = {}
        for i, body in enumerate(bodies):
            assets.update(self.publication(body, source=self.source+str(i)))
            payloads[hashlib.sha256(body).hexdigest()] = body
        attempts = []
        def interrupted(capture, path, repository):
            attempts.append(capture['sha256'])
            if len(attempts) == 2:
                raise KeyboardInterrupt('worker stopped')
            path.write_bytes(payloads[capture['sha256']])
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            with self.assertRaises(KeyboardInterrupt):
                self.recover(root, assets, interrupted)
            records = json.loads((root/'data/catalog.json').read_text())['source_documents']
            self.assertEqual(len(records), 1)
            self.assertEqual(records[0]['sha256'], attempts[0])
