"""Authenticated web discovery must never archive private account material."""
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from sonos_firmware import web_archive, web_auth
from tests.apps.test_web_archive import WebArchiveTests


class AuthenticatedCaptureTests(unittest.TestCase):
    def test_only_same_origin_static_urls_are_allowed(self):
        target = 'https://play.sonos.com/_next/static/chunks/app.js'
        self.assertEqual(web_auth.static_url(target+'?secret=private', 'play.sonos.com'), target)
        for url in ('https://login.sonos.com/signin',
                    'https://play.sonos.com/api/households',
                    'https://someone@play.sonos.com/_next/static/app.js',
                    'http://play.sonos.com/_next/static/app.js',
                    'https://play.sonos.com:1234/_next/static/app.js',
                    'https://play.sonos.com:invalid/_next/static/app.js'):
            self.assertIsNone(web_auth.static_url(url, 'play.sonos.com'), url)

    def test_authenticated_browser_uses_observed_okta_form_and_keeps_session_ephemeral(self):
        import sys
        import types
        html = '<script src="/_next/static/chunks/app.js"></script><div>private@example.org</div>'
        static = 'https://play.sonos.com/_next/static/chunks/app.js'
        class Response:
            url = static
            status = 200
            headers = {'content-type': 'text/javascript', 'set-cookie': 'private-session'}
            def body(self):
                return b'console.log("public static code");'
        class Locator:
            def __init__(self, page, selector):
                self.page, self.selector = page, selector
            def wait_for(self, **kwargs):
                pass
            def fill(self, value):
                self.page.filled.append((self.selector, value))
            def click(self):
                self.page.clicked.append(self.selector)
            def count(self):
                return 0
        class Page:
            url = 'https://login.sonos.com/'
            def __init__(self):
                self.filled, self.clicked = [], []
            def on(self, event, callback):
                self.callback = callback
            def goto(self, url, **kwargs):
                self.url = 'https://login.sonos.com/'
            def locator(self, selector):
                return Locator(self, selector)
            def wait_for_url(self, predicate, **kwargs):
                self.url = 'https://play.sonos.com/'
                self.callback(Response())
                self.assert_url_valid = predicate(self.url)
                assert self.assert_url_valid
            def wait_for_load_state(self, *args, **kwargs):
                pass
            def content(self):
                return html
        class Context:
            def __init__(self):
                self.page = Page()
                self.request = self
            def new_page(self):
                return self.page
            def get(self, url, **kwargs):
                return Response()
        class Browser:
            closed = False
            def __init__(self):
                self.context = Context()
            def new_context(self, **kwargs):
                assert not kwargs.get('record_har_path')
                return self.context
            def close(self):
                self.closed = True
        browser = Browser()
        driver = types.SimpleNamespace(chromium=types.SimpleNamespace(launch=lambda **kw: browser))
        class Session:
            def __enter__(self):
                return driver
            def __exit__(self, *args):
                pass
        module = types.ModuleType('playwright.sync_api')
        module.sync_playwright = Session
        module.Error = RuntimeError
        module.TimeoutError = TimeoutError
        with patch.dict(sys.modules, {'playwright': types.ModuleType('playwright'),
                                      'playwright.sync_api': module}):
            with tempfile.TemporaryDirectory() as temporary:
                doc,metadata = web_auth.capture_authenticated(
                    'controller', Path(temporary), 'fixture', [], 'private@example.org', 'fake-password')
                self.assertTrue(doc['complete'])
                self.assertEqual(doc['captured_total'], 2)
                self.assertNotIn('private@example.org', metadata.read_text())
                self.assertNotIn('fake-password', metadata.read_text())
        self.assertTrue(browser.closed)
        self.assertEqual(browser.context.page.filled, [
            ('input[name="username"]', 'private@example.org'),
            ('input[name="password"]', 'fake-password')])
        self.assertEqual(browser.context.page.clicked, ['input#okta-signin-submit'])

    def test_login_html_returned_as_a_javascript_chunk_is_not_published(self):
        def fetch(url):
            if url == web_archive.APPS['controller']['entry_url']:
                return {'requested_url': url, 'final_url': url, 'status': 200,
                        'redirects': [], 'headers': {'content-type':'text/html'},
                        'body': b'<script src="/_next/static/chunks/app.js"></script>'}
            if url.endswith('.js'):
                return {'requested_url': url, 'final_url': url, 'status': 200,
                        'redirects': [], 'headers': {'content-type':'text/javascript'},
                        'body': b'<!DOCTYPE html><html>private account page</html>'}
            return {'requested_url': url, 'final_url': url, 'status': 200,
                    'redirects': [], 'headers': {'content-type':'application/manifest+json'},
                    'body': b'{}'}
        with tempfile.TemporaryDirectory() as temporary:
            doc,metadata = web_archive.capture('controller',Path(temporary),'fixture',
                                               fetcher=fetch,authenticated=True)
            self.assertFalse(doc['complete'])
            self.assertEqual(doc['actionable_gap_total'],1)
            blocked = next(r for r in doc['resources'] if r['requested_url'].endswith('.js'))
            self.assertEqual(blocked['outcome'],'gated-or-mislabeled')
            self.assertNotIn('sha256',blocked)
            self.assertNotIn('private account page',metadata.read_text())

    def test_signed_in_html_is_only_a_discovery_source(self):
        private = 'private-account-email@example.org'
        html = ('<html><script src="/_next/static/chunks/app.js"></script>'
                f'<div>{private}</div></html>').encode()
        def fetch(url):
            if url == web_archive.APPS['controller']['entry_url']:
                return {'requested_url': url, 'final_url': url+'?code=private-oauth-code',
                        'status': 200, 'redirects': [{'location': 'https://login.sonos.com/?code=secret'}],
                        'headers': {'content-type': 'text/html', 'set-cookie': 'account-session=secret'},
                        'body': html}
            self.assertTrue(url.endswith('/_next/static/chunks/app.js') or
                            url.endswith('/manifest.webmanifest'))
            return {'requested_url': url, 'final_url': url, 'status': 200, 'redirects': [],
                    'headers': {'content-type': 'text/javascript', 'set-cookie': 'secret=private'},
                    'body': b'window.sonosFixture = true;'}
        with tempfile.TemporaryDirectory() as temporary:
            dest=Path(temporary)
            doc,metadata=web_archive.capture('controller',dest,'signed-in',
                                             fetcher=fetch,authenticated=True)
            entry=next(row for row in doc['resources'] if row['requested_url']=='https://play.sonos.com/')
            self.assertEqual(entry['outcome'],'authenticated-shell')
            self.assertNotIn('sha256',entry)
            self.assertNotIn('file',entry)
            self.assertEqual(entry['final_url'],'https://play.sonos.com/')
            self.assertTrue(doc['identity_complete'])
            self.assertTrue(doc['complete'])
            self.assertEqual(doc['gap_total'],0)
            self.assertGreater(doc['captured_total'],0)
            self.assertTrue(all(row['headers'].keys() == {'content-type'} for row in doc['resources']))
            self.assertNotIn(private,metadata.read_text())
            self.assertNotIn('set-cookie',metadata.read_text())
            self.assertNotIn('private-oauth-code',metadata.read_text())
            self.assertFalse(any(private.encode() in path.read_bytes()
                                 for path in (dest/'controller'/'signed-in'/'bodies').iterdir()))


class ActionRequiredTests(unittest.TestCase):
    setUp = WebArchiveTests.setUp
    fetch = WebArchiveTests.fetch
    upload = WebArchiveTests.upload
    run_archive = WebArchiveTests.run_archive
    def test_old_login_assets_are_not_carried_into_a_new_authenticated_capture(self):
        from sonos_firmware.storage import atomic_json
        previous = {
            'repository': 'fresh/archive', 'app': 'controller',
            'capture_id': 'public-old', 'captured_at': '2026-01-01T00:00:00+00:00',
            'deployment_fingerprint': None, 'identity_complete': False,
            'complete': False, 'public_capture_done': True,
            'pending_urls': [], 'resources': [
                {'requested_url': 'https://play.sonos.com/_next/static/chunks/old-login.js',
                 'outcome': 'gated-or-redirected'},
                {'requested_url': 'https://play.sonos.com/_next/static/chunks/old-version.js',
                 'outcome': 'http-error'},
            ],
        }
        atomic_json(self.receipt, {'schema_version': 1, 'deployments': [previous]})
        observed = []
        def authenticated(app, destination, capture_id, pending_urls, email, password):
            observed.extend(pending_urls)
            return web_archive.capture(app, destination, capture_id,
                                       pending_urls=pending_urls,
                                       fetcher=self.fetch, authenticated=True)
        from sonos_firmware import web_auth
        with patch.dict(os.environ, {'SONOS_WEB_EMAIL': 'fixture@example.org',
                                     'SONOS_WEB_PASSWORD': 'not-real',
                                     'EVENT': 'workflow_dispatch'}), \
             patch.object(web_auth, 'capture_authenticated', side_effect=authenticated):
            result = self.run_archive(('controller',))
        self.assertEqual(observed, [])
        new_capture = next(row for row in result['deployments'] if row['capture_id'] == 'fixture')
        self.assertEqual(new_capture['gap_total'], 0)
        self.assertTrue(new_capture['complete'])

    def test_actions_report_missing_credentials_without_exposing_login_data(self):
        with patch.dict(os.environ, {'GITHUB_ACTIONS': 'true',
                                     'GITHUB_REPOSITORY': 'fresh/archive',
                                     'SONOS_WEB_EMAIL': '', 'SONOS_WEB_PASSWORD': ''}):
            result=self.run_archive(('controller',))
        self.assertEqual(result['status'],'partial')
        self.assertEqual(result['user_actions'][0]['reason'],'credentials-not-configured')
        self.assertIn('SONOS_WEB_EMAIL',self.receipt.read_text())
        self.assertEqual(len(result['deployments']),1)

    def test_login_challenge_is_actionable_and_does_not_publish_private_bytes(self):
        from sonos_firmware import web_auth
        with patch.dict(os.environ, {'SONOS_WEB_EMAIL': 'private@example.org',
                                     'SONOS_WEB_PASSWORD': 'private-fake-password'}), \
             patch.object(web_auth,'capture_authenticated',
                          side_effect=web_auth.LoginRequired('interactive-verification-required')) as login:
            result=self.run_archive(('controller',))
        login.assert_called_once()
        self.assertEqual(result['status'],'partial')
        self.assertEqual(result['user_actions'][0]['reason'],'interactive-verification-required')
        self.assertEqual(self.uploads,[])
        self.assertNotIn('private@example.org',self.receipt.read_text())
        self.assertNotIn('private-fake-password',self.receipt.read_text())

    def test_authentication_failure_is_not_retried_every_hour(self):
        from sonos_firmware import web_auth
        with patch.dict(os.environ, {'SONOS_WEB_EMAIL': 'private@example.org',
                                     'SONOS_WEB_PASSWORD': 'private-fake-password',
                                     'EVENT': 'schedule'}), \
             patch.object(web_auth, 'capture_authenticated',
                          side_effect=web_auth.LoginRequired('sign-in-not-completed')) as login:
            first = self.run_archive(('controller',))
            second = web_archive.archive_apps(('controller',), self.root/'second-worker',
                                              self.receipt, 'fresh/archive',
                                              capture_id='second-capture', upload=True)
        self.assertEqual(first['status'], 'partial')
        self.assertEqual(second['status'], 'partial')
        login.assert_called_once()
        self.assertEqual(len(self.uploads), 0)
        self.assertIn('sign-in-not-completed', self.receipt.read_text())

    def test_successful_authenticated_capture_clears_previous_user_action(self):
        from sonos_firmware import web_auth
        with patch.dict(os.environ, {'SONOS_WEB_EMAIL':'example@example.org',
                                     'SONOS_WEB_PASSWORD':'fake-secret', 'EVENT':'workflow_dispatch'}):
            with patch.object(web_auth,'capture_authenticated',
                side_effect=lambda app,dest,capture_id,pending_urls,email,password:
                    web_archive.capture(app,dest,capture_id,pending_urls=pending_urls,
                                        fetcher=self.fetch,authenticated=True)):
                result=self.run_archive(('controller',))
        self.assertEqual(result['status'],'ok')
        self.assertNotIn('user_actions',result)
        self.assertTrue(result['deployments'][0]['complete'])
        self.assertNotIn('example@example.org',self.receipt.read_text())
        self.assertNotIn('fake-secret',self.receipt.read_text())
        self.assertEqual(len(self.uploads),2)
