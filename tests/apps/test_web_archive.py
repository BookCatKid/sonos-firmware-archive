"""First-time web capture and interrupted publication use the real publisher."""
from contextlib import redirect_stdout
import hashlib
import io
import json
import os
import tempfile
import unittest
import subprocess
import urllib.error
from pathlib import Path
from unittest.mock import patch

from sonos_firmware import releases, release_series, web_archive as web, web_auth
from tests.apps.test_app_archive import FakeGitHub


class WebArchiveTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.receipt = self.root/'data/apps/web-app-archive.json'
        self.github = FakeGitHub()
        self.uploads = []
        self.lose_response = False
        for mocked in (
            patch.object(releases, 'remote_assets', side_effect=self.github.assets),
            patch.object(releases.subprocess, 'run', side_effect=self.github.command),
            patch.object(releases, 'public_release', side_effect=lambda repo, tag: {'id': tag}),
            patch.object(releases, 'upload_streaming', side_effect=self.upload),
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

    def upload(self, repository, tag, name, path):
        if len(self.github.releases[(repository, tag)]) >= 1000:
            raise subprocess.CalledProcessError(1, 'upload', stderr='file_count limited to 1000 assets per release')
        body = path.read_bytes()
        self.github.releases[(repository, tag)][name] = {
            'size': len(body), 'digest': 'sha256:'+hashlib.sha256(body).hexdigest(),
            'browser_download_url': f'https://github.com/{repository}/releases/download/{tag}/{name}'}
        self.uploads.append(name)
        if self.lose_response and name.endswith('.js'):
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
        captures = result['deployments'][0]['resources']
        self.assertTrue(all(row['release_tag'] == tag+'-part-2' for row in captures))

    def test_capture_crossing_remaining_capacity_records_each_actual_release(self):
        tag = web.APPS['pro']['release_tag']
        self.github.releases[('fresh/archive', tag)] = {f'old-{i}': {'size': 1} for i in range(999)}
        result = self.run_archive()
        self.assertEqual(result['status'], 'ok')
        self.assertEqual(len(self.github.releases[('fresh/archive', tag)]), 1000)
        deployment = result['deployments'][0]
        captures = deployment['resources']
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
        self.assertEqual(self.uploads, uploads)
        self.assertTrue(all(row['release_tag'] == tag+'-part-2'
            for row in result['deployments'][0]['resources']))


    def run_archive(self, apps=('pro',), *, capture_id='fixture', **kwargs):
        return web.archive_apps(apps, self.root/'worker', self.receipt, 'fresh/archive',
                                capture_id=capture_id, upload=True, **kwargs)

    def test_empty_archive_creates_its_own_release_and_verifies_every_capture(self):
        self.assertEqual(self.github.releases, {})
        result = self.run_archive()
        self.assertEqual(result['status'], 'ok')
        self.assertEqual(result['pending_total'], 0)
        deployment, = result['deployments']
        self.assertTrue(deployment['complete'])
        self.assertEqual(deployment['captured_total'], 2)
        self.assertEqual(len(self.uploads), 2)
        self.assertNotIn('bundle', deployment)
        self.assertNotIn(str(self.root), self.receipt.read_text())
        for capture in deployment['resources']:
            self.assertEqual(capture['status'], 'verified')
            self.assertEqual(capture['repository'], 'fresh/archive')


    def test_unchanged_capture_does_not_duplicate_bodies(self):
        first = self.run_archive()
        first_receipt = self.receipt.read_bytes()
        previous_uploads = list(self.uploads)
        prior = first['deployments'][0]
        self.assertTrue(all(row['release_asset'] == row['sha256'] + '.js'
            for row in prior['resources'] if row['requested_url'].endswith('.js')))
        self.assertNotIn('bundle', prior)
        repeated = web.archive_apps(('pro',), self.root/'worker', self.receipt,
                                    'fresh/archive', capture_id='another-capture', upload=True)
        self.assertEqual(self.uploads, previous_uploads)
        self.assertEqual(self.receipt.read_bytes(), first_receipt)
        self.assertEqual(repeated['deployments'][0]['capture_id'], prior['capture_id'])

    def test_missing_login_is_saved_even_when_public_captures_are_unchanged(self):
        with patch.dict(os.environ, GITHUB_ACTIONS='false',
                        SONOS_WEB_EMAIL='', SONOS_WEB_PASSWORD=''):
            baseline = self.run_archive(('controller', 'pro'))
        self.assertNotIn('user_actions', baseline)
        previous_uploads = self.uploads[:]
        with patch.dict(os.environ, GITHUB_ACTIONS='true', GITHUB_REPOSITORY='fresh/archive',
                        SONOS_WEB_EMAIL='', SONOS_WEB_PASSWORD=''):
            self.run_archive(('controller', 'pro'), capture_id='missing')
            first = self.receipt.read_bytes()
            persisted = json.loads(first)
            self.assertEqual(persisted['user_actions'][0]['reason'], 'credentials-not-configured')
            self.assertEqual(persisted['status'], 'partial')
            self.assertEqual(persisted['deployments'], baseline['deployments'])
            self.run_archive(('controller', 'pro'), capture_id='still-missing')
        self.assertEqual(self.receipt.read_bytes(), first)
        self.assertEqual(self.uploads, previous_uploads)

    def test_unchanged_authenticated_capture_reports_fresh_sign_in(self):
        def captured(app, destination, capture_id, pending_urls, _email, _password):
            return web.capture(app, destination, capture_id, pending_urls=pending_urls, authenticated=True)

        with patch.dict(os.environ, SONOS_WEB_EMAIL='fixture', SONOS_WEB_PASSWORD='fixture'):
            with patch.object(web_auth, 'capture_authenticated', side_effect=captured):
                first = self.run_archive(('controller',))
                previous_uploads = self.uploads[:]
                prior_receipt = self.receipt.read_bytes()
                output = io.StringIO()
                with redirect_stdout(output):
                    self.run_archive(('controller',), capture_id='unchanged')
                self.assertIn('controller: sign-in verified', output.getvalue().splitlines())
                self.assertEqual(self.receipt.read_bytes(), prior_receipt)
                self.assertEqual(self.uploads, previous_uploads)
            output = io.StringIO()
            with patch.object(web_auth, 'capture_authenticated',
                              side_effect=web_auth.LoginRequired('interactive-verification-required')):
                with redirect_stdout(output):
                    blocked = self.run_archive(('controller',))
        self.assertNotIn('controller: sign-in verified', output.getvalue().splitlines())
        self.assertEqual(blocked['user_actions'][0]['reason'], 'interactive-verification-required')
        self.assertEqual(blocked['deployments'], first['deployments'])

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
        # Identical JavaScript at different URLs is not uploaded again.
        self.assertEqual(len(self.uploads) - baseline, 1)

    def test_bundled_locale_module_ids_are_not_discovered_as_web_assets(self):
        entry = web.APPS['controller']['entry_url']
        chunk = entry + '_next/static/chunks/compiled.js'
        module = entry + '_next/static/chunks/actual-module.js'
        js = (b'var modules=(0,loader.b)({'
              b'"../locales/en-US/login.json":()=>e.A(857818),'
              b'"./locales/fr-FR/settings.json":()=>e.A(875313)});'
              b'import("./actual-module.js");')
        requests = []
        def fetch(url):
            requests.append(url)
            result = self.fetch(url)
            if url == entry:
                result['body'] = b'<script src="/_next/static/chunks/compiled.js"></script>'
            elif url == chunk:
                result['body'] = js
            return result
        with patch.object(web, 'fetch', side_effect=fetch):
            document = self.run_archive(('controller',))['deployments'][0]
        self.assertEqual(document['gap_total'], 0)
        self.assertIn(chunk, requests)
        self.assertIn(module, requests)
        self.assertFalse(any('/locales/' in url for url in requests))
        self.assertEqual(document['captured_total'], len(requests))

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
        self.assertEqual(len(self.uploads) - baseline, 1)
        self.assertIn(original_js, self.github.releases[('fresh/archive', web.APPS['pro']['release_tag'])])

    def test_identical_content_is_reused_across_web_apps(self):
        self.run_archive(('controller',))
        before = list(self.uploads)
        pro = web.archive_apps(('pro',), self.root/'worker', self.receipt,
                               'fresh/archive', capture_id='another-capture', upload=True)
        self.assertEqual(self.uploads, before)
        self.assertEqual(len(pro['deployments']), 2)
        pro_capture = next(row for row in pro['deployments'] if row['app'] == 'pro')
        self.assertTrue(all(row['release_tag'] == web.APPS['controller']['release_tag']
                            for row in pro_capture['resources'] if row.get('status') == 'verified'))
        self.assertNotIn('bundle', pro_capture)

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
        self.assertFalse(result['coverage']['controller']['complete'])
        self.assertEqual(result['coverage']['controller']['scope'], 'public')
        # But nothing retryable remains, so the worker finished what it can do.
        self.assertEqual(deployment['gated_total'], 1)
        self.assertEqual(deployment['actionable_gap_total'], 0)
        self.assertTrue(deployment['public_capture_done'])
        self.assertEqual(result['status'], 'partial')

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
        self.assertEqual(self.uploads, uploads)
        self.assertNotIn(str(self.root), self.receipt.read_text())
        self.assertEqual(result['status'], 'ok')

    def test_latest_authenticated_deployment_resolves_earlier_public_coverage_gap(self):
        from sonos_firmware.storage import atomic_json
        old = {'repository': 'fresh/archive', 'app': 'controller',
               'capture_id': 'public', 'captured_at': '2026-10-01T00:00:00+00:00',
               'complete': False, 'identity_complete': False, 'captured_total': 4,
               'gap_total': 90, 'boundary': 'Public deployment bytes only'}
        current = {**old, 'capture_id': 'authenticated',
                   'captured_at': '2026-12-06T00:00:00+00:00',
                   'identity_complete': True, 'complete': True,
                   'captured_total': 171, 'gap_total': 0,
                   'boundary': 'Authenticated static deployment assets only'}
        atomic_json(self.receipt, {'schema_version': 1, 'deployments': [old, current]})
        state = __import__('json').loads(self.receipt.read_text())
        web._save_receipt(self.receipt, state, 'fresh/archive')
        self.assertEqual(state['status'], 'ok')
        self.assertEqual(state['coverage']['controller']['scope'], 'authenticated')
        self.assertTrue(state['coverage']['controller']['complete'])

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

    def test_retry_uploads_retained_missing_assets_without_recapturing(self):
        def fail_script(repository, tag, name, path):
            if name.endswith('.js'):
                raise OSError('upload failed before storing JavaScript')
            return self.upload(repository, tag, name, path)
        with patch.object(releases, 'upload_streaming', side_effect=fail_script):
            first = self.run_archive()
        self.assertEqual(first['pending_total'], 1)
        with patch.object(web, 'capture', side_effect=AssertionError('must reuse retained capture')) as capture:
            result = self.run_archive()
        capture.assert_not_called()
        self.assertEqual(result['status'], 'ok')
        self.assertEqual(result['pending_total'], 0)
        self.assertEqual(len(self.uploads), 2)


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
