"""First-time web capture and interrupted publication use the real publisher."""
import hashlib
import tempfile
import unittest
import subprocess
import urllib.error
from pathlib import Path
from unittest.mock import patch

from sonos_firmware import releases, release_series, web_archive as web
from tests.apps.test_app_archive import FakeGitHub


class WebArchiveTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.receipt = self.root/'data/apps/web-app-archive.json'
        self.github = FakeGitHub()
        self.uploads = []
        self.stored_bytes = {}
        self.lose_response = False
        for mocked in (
            patch.object(releases, 'remote_assets', side_effect=self.github.assets),
            patch.object(releases.subprocess, 'run', side_effect=self.github.command),
            patch.object(releases, 'public_release', side_effect=lambda repo, tag: {'id': tag}),
            patch.object(releases, 'upload_streaming', side_effect=self.upload),
            patch.object(web, 'download_verified', side_effect=self.download),
            patch.object(release_series, 'matching_tags', side_effect=self.github.matching_tags),
            patch.object(releases.time, 'sleep'),
            patch.object(web, 'fetch', side_effect=self.fetch),
        ):
            mocked.start()
            self.addCleanup(mocked.stop)

    def fetch(self, url):
        body = b'<html><script src="/_next/static/app.js"></script></html>' if url.endswith('/') else b'window.fixture=1;'
        return {'requested_url': url, 'final_url': url, 'status': 200, 'redirects': [],
                'headers': {'content-type': 'text/html' if url.endswith('/') else 'application/javascript'}, 'body': body}

    def download(self, source, destination, repository):
        body = self.stored_bytes[(repository, source['release_tag'], source['release_asset'])]
        self.assertEqual(len(body), source['bytes'])
        self.assertEqual(hashlib.sha256(body).hexdigest(), source['sha256'])
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(body)

    def upload(self, repository, tag, name, path):
        if len(self.github.releases[(repository, tag)]) >= 1000:
            raise subprocess.CalledProcessError(1, 'upload', stderr='file_count limited to 1000 assets per release')
        body = path.read_bytes()
        self.stored_bytes[(repository, tag, name)] = body
        self.github.releases[(repository, tag)][name] = {
            'size': len(body), 'digest': 'sha256:'+hashlib.sha256(body).hexdigest(),
            'browser_download_url': f'https://github.com/{repository}/releases/download/{tag}/{name}'}
        self.uploads.append(name)
        if self.lose_response and name.endswith('complete.tar.gz'):
            self.lose_response = False
            self.github.inventory_failure = urllib.error.URLError('inventory unavailable after lost upload response')
            raise TimeoutError('response lost after publication')
        return self.github.releases[(repository, tag)][name]

    def test_full_release_continues_without_deleting_earlier_capture_assets(self):
        tag = web.APPS['pro']['release_tag']
        old = {f'20200101T000000Z--old-{i}.js': {'size': 1} for i in range(1000)}
        self.github.releases[('fresh/archive', tag)] = dict(old)
        result = self.run_archive()
        self.assertEqual(result['status'], 'ok')
        self.assertEqual(self.github.releases[('fresh/archive', tag)], old)
        captures = [*result['deployments'][0]['resources'], result['deployments'][0]['bundle']]
        self.assertTrue(all(row['release_tag'] == tag+'-part-2' for row in captures))

    def test_capture_crossing_remaining_capacity_records_each_actual_release(self):
        tag = web.APPS['pro']['release_tag']
        self.github.releases[('fresh/archive', tag)] = {f'old-{i}': {'size': 1} for i in range(999)}
        result = self.run_archive()
        self.assertEqual(result['status'], 'ok')
        self.assertEqual(len(self.github.releases[('fresh/archive', tag)]), 1000)
        deployment = result['deployments'][0]
        captures = [*deployment['resources'], deployment['bundle']]
        self.assertEqual({row['release_tag'] for row in captures}, {tag, tag+'-part-2'})

    def test_overflow_recovery_needs_neither_cached_bytes_nor_a_working_site(self):
        tag = web.APPS['pro']['release_tag']
        self.github.releases[('fresh/archive', tag)] = {f'old-{i}': {'size': 1} for i in range(1000)}
        self.lose_response = True
        self.assertEqual(self.run_archive()['status'], 'partial')
        uploads = list(self.uploads)
        with patch.object(web, 'capture', side_effect=OSError('site unavailable')):
            result = web.archive_apps(('pro',), self.root/'empty-worker', self.receipt, 'fresh/archive',
                                      capture_id='fixture', upload=True)
        self.assertEqual(result['status'], 'ok')
        self.assertEqual(self.uploads[:len(uploads)], uploads)
        self.assertEqual(len(self.uploads), 3)
        self.assertTrue(all(row['release_tag'] == tag+'-part-2'
            for row in [*result['deployments'][0]['resources'], result['deployments'][0]['bundle']]))


    def run_archive(self, apps=('pro',), **kwargs):
        return web.archive_apps(apps, self.root/'worker', self.receipt, 'fresh/archive',
                                capture_id='fixture', upload=True, **kwargs)

    def test_empty_archive_creates_its_own_release_and_verifies_every_capture(self):
        self.assertEqual(self.github.releases, {})
        result = self.run_archive()
        self.assertEqual(result['status'], 'ok')
        self.assertEqual(result['pending_total'], 0)
        deployment, = result['deployments']
        self.assertTrue(deployment['complete'])
        self.assertEqual(deployment['captured_total'], 2)
        self.assertEqual(len(self.uploads), 3)
        self.assertNotIn(str(self.root), self.receipt.read_text())
        for capture in [*deployment['resources'], deployment['bundle']]:
            self.assertEqual(capture['status'], 'verified')
            self.assertEqual(capture['repository'], 'fresh/archive')


    def test_unchanged_capture_does_not_duplicate_bodies_or_bundle(self):
        first = self.run_archive()
        first_receipt = self.receipt.read_bytes()
        previous_uploads = list(self.uploads)
        prior = first['deployments'][0]
        self.assertTrue(all(row['release_asset'] == row['sha256'] + '.js'
            for row in prior['resources'] if row['requested_url'].endswith('.js')))
        self.assertEqual(prior['bundle']['release_asset'],
                         f"sonos-pro-{prior['bundle']['sha256']}--complete.tar.gz")
        repeated = web.archive_apps(('pro',), self.root/'worker', self.receipt,
                                    'fresh/archive', capture_id='another-capture', upload=True)
        self.assertEqual(self.uploads, previous_uploads)
        self.assertEqual(self.receipt.read_bytes(), first_receipt)
        self.assertEqual(repeated['deployments'][0]['capture_id'], prior['capture_id'])

    def test_reusing_identical_bytes_at_another_url_only_uploads_once(self):
        self.run_archive()
        baseline = len(self.uploads)
        entry = web.APPS['pro']['entry_url']
        def fetch(url):
            result = self.fetch(url)
            if url == entry:
                result['body'] = (b'<html><script src="/_next/static/app.js"></script>'
                                  b'<script src="/_next/static/second.js"></script></html>')
            return result
        with patch.object(web, 'fetch', side_effect=fetch):
            result = web.archive_apps(('pro',), self.root/'worker', self.receipt,
                                      'fresh/archive', capture_id='new-page', upload=True)
        deployment = next(x for x in result['deployments'] if x['capture_id'] == 'new-page')
        scripts = [x for x in deployment['resources'] if x['requested_url'].endswith('.js')]
        self.assertEqual(len(scripts), 2)
        self.assertEqual(scripts[0]['release_asset'], scripts[1]['release_asset'])
        self.assertEqual(scripts[0]['release_url'], scripts[1]['release_url'])
        # Only the changed index body and one new bundle need uploading.
        self.assertEqual(len(self.uploads) - baseline, 2)

    def test_changed_resource_bytes_are_preserved_under_a_new_hash(self):
        first = self.run_archive()
        original_js = next(x['release_asset'] for x in first['deployments'][0]['resources']
                           if x['requested_url'].endswith('.js'))
        baseline = len(self.uploads)
        def fetch(url):
            result = self.fetch(url)
            if url.endswith('.js'):
                result['body'] = b'window.fixture=2;'
            return result
        with patch.object(web, 'fetch', side_effect=fetch):
            result = web.archive_apps(('pro',), self.root/'worker', self.receipt,
                                      'fresh/archive', capture_id='changed-script', upload=True)
        changed = next(x for x in result['deployments'][0]['resources']
                       if x['requested_url'].endswith('.js') and x['sha256'] != hashlib.sha256(b'window.fixture=1;').hexdigest())
        self.assertNotEqual(changed['release_asset'], original_js)
        self.assertEqual(changed['release_asset'], changed['sha256']+'.js')
        self.assertEqual(len(self.uploads) - baseline, 2)
        self.assertIn(original_js, self.github.releases[('fresh/archive', web.APPS['pro']['release_tag'])])

    def test_public_login_shell_and_its_scripts_are_preserved_without_claiming_controller_access(self):
        entry = web.APPS['controller']['entry_url']
        script = entry+'_next/static/public-login.js'
        calls = []
        def fetch(url):
            calls.append(url)
            result = self.fetch(url)
            if url == entry:
                result.update(final_url=entry+'en-us/login?callbackUrl=fixture',
                              body=b'<html><script src="/_next/static/public-login.js"></script></html>')
            return result
        with patch.object(web, 'fetch', side_effect=fetch):
            result = self.run_archive(('controller',))
        deployment, = result['deployments']
        self.assertIn(script, calls)
        shell = next(row for row in deployment['resources'] if row['requested_url'] == entry)
        self.assertEqual(shell['outcome'], 'gated-or-redirected')
        self.assertEqual(shell['status'], 'verified')
        self.assertIn(shell['release_asset'], self.uploads)
        self.assertTrue(any(row['requested_url'] == script and row['status'] == 'verified'
                            for row in deployment['resources']))
        # The deployment itself was never captured: no identity, so not complete.
        self.assertFalse(deployment['complete'])
        self.assertFalse(deployment['identity_complete'])
        # But nothing retryable remains, so the worker finished what it can do.
        self.assertEqual(deployment['gated_total'], 1)
        self.assertEqual(deployment['actionable_gap_total'], 0)
        self.assertTrue(deployment['public_capture_done'])
        self.assertEqual(result['status'], 'ok')

    def test_login_html_returned_for_a_script_does_not_become_that_script(self):
        entry = web.APPS['pro']['entry_url']
        script = entry+'_next/static/app.js'
        def fetch(url):
            result = self.fetch(url)
            if url == script:
                result.update(final_url=entry+'en-us/login', body=b'<html>Sign in</html>',
                              headers={'content-type': 'text/html'})
            return result
        with patch.object(web, 'fetch', side_effect=fetch):
            result = self.run_archive()
        deployment, = result['deployments']
        row = next(row for row in deployment['resources'] if row['requested_url'] == script)
        self.assertEqual(row['outcome'], 'gated-or-redirected')
        self.assertNotIn('release_asset', row)
        # A gated resource is terminal: no retry retrieves it without credentials,
        # so it must not hold the deployment open as incomplete work.
        self.assertEqual(deployment['gated_total'], 1)
        self.assertEqual(deployment['actionable_gap_total'], 0)
        self.assertTrue(deployment['complete'])


    def test_lost_upload_response_reconciles_without_original_worker_or_source(self):
        self.lose_response = True
        first = self.run_archive()
        self.assertEqual(first['status'], 'partial')
        self.assertEqual(first['deployments'], [])
        self.assertEqual(len(first['pending_captures']), 1)
        uploads = list(self.uploads)
        with patch.object(web, 'capture', side_effect=OSError('source no longer serves original bytes')):
            result = web.archive_apps(('pro',), self.root/'new-worker', self.receipt, 'fresh/archive',
                                      capture_id='fixture', upload=True)
        self.assertEqual(len(result['deployments']), 1)
        self.assertEqual(result['pending_total'], 0)
        self.assertEqual(self.uploads[:len(uploads)], uploads)
        self.assertEqual(len(self.uploads), 3)
        self.assertNotIn(str(self.root), self.receipt.read_text())
        self.assertEqual(result['status'], 'ok')

    def test_programming_error_fails_immediately_without_running_another_app(self):
        captured = []
        def capture(app, *args, **kwargs):
            captured.append(app)
            raise TypeError('capture implementation bug')
        with patch.object(web, 'capture', side_effect=capture):
            with self.assertRaisesRegex(TypeError, 'capture implementation bug'):
                self.run_archive(('pro', 'controller'))
        self.assertEqual(captured, ['pro'])

    def test_upload_programming_error_does_not_discard_retained_capture(self):
        with patch.object(web, 'upload_capture', side_effect=TypeError('upload implementation bug')):
            with self.assertRaisesRegex(TypeError, 'upload implementation bug'):
                self.run_archive()
        import json
        receipt = json.loads(self.receipt.read_text())
        self.assertEqual(len(receipt['pending_captures']), 1)
        self.assertEqual(receipt['deployments'], [])

    def test_published_bundle_recovers_missing_resources_on_fresh_worker(self):
        def interrupt_after_bundle(repository, tag, name, path):
            if name.endswith('complete.tar.gz'):
                return self.upload(repository, tag, name, path)
            raise OSError('worker interrupted after saving the complete bundle')
        with patch.object(releases, 'upload_streaming', side_effect=interrupt_after_bundle):
            first = self.run_archive()
        self.assertEqual(first['status'], 'partial')
        self.assertEqual(len(first['pending_captures']), 1)
        self.assertEqual(len(self.uploads), 1)
        self.assertTrue(self.uploads[0].endswith('complete.tar.gz'))
        with patch.object(web, 'capture', side_effect=AssertionError('must not recapture')):
            result = web.archive_apps(('pro',), self.root/'fresh-worker', self.receipt,
                                      'fresh/archive', capture_id='fixture', upload=True)
        self.assertEqual(result['status'], 'ok')
        self.assertEqual(result['pending_total'], 0)
        self.assertEqual(len(result['deployments']), 1)
        self.assertTrue(all(row['status'] == 'verified'
                            for row in [*result['deployments'][0]['resources'],
                                        result['deployments'][0]['bundle']]))
        self.assertEqual(len(self.uploads), 3)

    def test_verified_bundle_cannot_satisfy_a_wrong_resource_receipt(self):
        import json
        from sonos_firmware.storage import atomic_json
        def interrupt_after_bundle(repository, tag, name, path):
            if name.endswith('complete.tar.gz'):
                return self.upload(repository, tag, name, path)
            raise OSError('stopped after publishing bundle')
        with patch.object(releases, 'upload_streaming', side_effect=interrupt_after_bundle):
            self.run_archive()
        state = json.loads(self.receipt.read_text())
        state['pending_captures'][0]['resources'][0]['sha256'] = '0' * 64
        atomic_json(self.receipt, state)
        with patch.object(web, 'capture', side_effect=AssertionError('must not recapture')):
            with self.assertRaisesRegex(ValueError, 'verified web bundle lacks recorded resource bytes'):
                web.archive_apps(('pro',), self.root/'new-worker', self.receipt,
                                 'fresh/archive', capture_id='fixture', upload=True)
        self.assertEqual(len(json.loads(self.receipt.read_text())['pending_captures']), 1)

    def test_missing_bytes_from_an_earlier_worker_do_not_abort_new_capture(self):
        def interrupt_before_bundle(repository, tag, name, path):
            raise OSError('previous worker was interrupted before bundle publication')
        with patch.object(releases, 'upload_streaming', side_effect=interrupt_before_bundle):
            first = self.run_archive()
        self.assertEqual(first['status'], 'partial')
        self.assertEqual(len(first['pending_captures']), 1)
        original = first['pending_captures'][0]
        # The older uploader could publish some bodies before its bundle.
        prior_body = next(row for row in original['resources'] if row.get('release_asset'))
        self.upload('fresh/archive', web.APPS['pro']['release_tag'], prior_body['release_asset'],
                    self.root/'worker'/'pro'/'fixture'/prior_body['file'])
        verified_before = set(self.uploads)
        self.assertEqual(len(verified_before), 1)

        # Exactly as in CI, the next runner has none of the original scratch
        # bodies. The missing unpublished asset cannot be called verified.
        recovered = web.archive_apps(('pro', 'controller'), self.root/'new-worker',
                                     self.receipt, 'fresh/archive',
                                     capture_id='replacement', upload=True)
        self.assertEqual(recovered['pending_total'], 1)
        self.assertEqual(recovered['status'], 'partial')
        self.assertIn('unpublished capture bytes unavailable',
                      recovered['pending_captures'][0]['error'])
        self.assertEqual(recovered['pending_captures'][0]['bundle']['sha256'],
                         original['bundle']['sha256'])
        self.assertEqual({row['app'] for row in recovered['deployments']},
                         {'pro', 'controller'})
        self.assertTrue(all(row['bundle']['status'] == 'verified'
                            for row in recovered['deployments']))
        self.assertEqual(verified_before & set(self.uploads), verified_before)

    def test_retry_uploads_retained_missing_assets_without_recapturing(self):
        def fail_bundle(repository, tag, name, path):
            if name.endswith('complete.tar.gz'):
                raise OSError('upload failed before storing bundle')
            return self.upload(repository, tag, name, path)
        with patch.object(releases, 'upload_streaming', side_effect=fail_bundle):
            first = self.run_archive()
        self.assertEqual(first['pending_total'], 1)
        with patch.object(web, 'capture', side_effect=AssertionError('must reuse retained capture')) as capture:
            result = self.run_archive()
        capture.assert_not_called()
        self.assertEqual(result['status'], 'ok')
        self.assertEqual(result['pending_total'], 0)
        self.assertEqual(len(self.uploads), 3)


    def test_collection_preflight_rejects_all_uploads_if_a_later_capture_collides(self):
        body = b'new fixture'
        path = self.root/'new.bin'
        path.write_bytes(body)
        capture = {'release_asset': 'new.bin', 'bytes': len(body), 'sha256': hashlib.sha256(body).hexdigest()}
        self.github.releases[('fresh/archive', 'tag')] = {
            'collision': {'size': 1, 'digest': 'sha256:'+'0'*64, 'url': 'https://example.invalid'}}
        with self.assertRaises(RuntimeError):
            releases.publish_collection('fresh/archive', 'tag', [(path, capture),
                (self.root/'missing', {**capture, 'release_asset': 'collision'})])
        self.assertEqual(self.uploads, [])
