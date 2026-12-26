import importlib.util
import urllib.error
import ssl
from sonos_firmware import installers
from pathlib import Path
import unittest
from unittest.mock import Mock, patch
ROOT = Path(__file__).resolve().parents[2]
def load(name):
    spec=importlib.util.spec_from_file_location(name,next((ROOT / 'scripts').rglob(name + '.py')))
    m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m);return m
class RedirectHistoryTests(unittest.TestCase):

    def test_live_outage_still_checks_archived_redirects(self):
        for name in ['discover_desktop_installers', 'discover_mobile_installers']:
            m = load(name)
            is_desktop = name == 'discover_desktop_installers'
            suffix = 'exe' if is_desktop else 'apk'
            discovered = f'https://update-software.sonos.com/software/Sonos_90.0-79210.{suffix}'
            def head(request, *, timeout):
                raise urllib.error.HTTPError(request.full_url, 302, 'archived redirect',
                                             {'Location': discovered}, None)
            opener = Mock()
            opener.open.side_effect = head
            with self.subTest(name=name), \
                 patch.object(m.tls_requests, 'Session', side_effect=OSError('live network unavailable')), \
                 patch.object(m.urllib.request, 'build_opener', return_value=opener):
                result = (m.check_direct_redirects(include_history=True) if is_desktop
                          else [m.resolve_latest_redirect(include_history=True)])
            self.assertTrue(any(row['location'] == discovered and
                                row['location_source'] in ('wayback', 'wayback-latest-redirect')
                                for row in result), result)
            self.assertTrue(any(row.get('error') for row in result))
            self.assertGreater(opener.open.call_count, 0)

    def test_probe_errors_do_not_hide_programming_faults(self):
        item = {'url': 'https://update.sonos.com/software/Sonos_1.exe'}
        with patch.object(installers, 'open_advertised', side_effect=TypeError('coding bug')):
            with self.assertRaisesRegex(TypeError, 'coding bug'):
                installers.probe_installer(item)
        with patch.object(installers, 'open_advertised', side_effect=OSError('network failed')):
            self.assertEqual(installers.probe_installer(item)['probe_error'], 'network failed')

    def test_tls_failure_defers_only_matching_host(self):
        bad = 'update-stage.sonos.com'
        good = 'update.sonos.com'
        candidates = [{'url': f'https://{host}/{i}.exe'} for host in (bad, good) for i in range(4)]
        def request(req, **kwargs):
            if bad in req.full_url:
                error = ssl.SSLCertVerificationError('expired')
                error.tls_host = bad
                raise urllib.error.URLError(error)
            response = Mock(status=200, headers={'Content-Length': '100'})
            response.__enter__ = Mock(return_value=response)
            response.__exit__ = Mock(return_value=False)
            return response
        with patch.object(installers, 'open_advertised', side_effect=request) as opened:
            rows = installers.probe_installers(candidates, 8)
        self.assertEqual(opened.call_count, 5)
        self.assertEqual(sum(bool(row.get('probe_error')) for row in rows), 1)
        self.assertEqual(sum(bool(row.get('probe_deferred')) for row in rows), 3)
        self.assertEqual(sum(row['http_status'] == 200 for row in rows), 4)

    def test_live_redirects_stop_before_requesting_private_hosts(self):
        for name in ['discover_desktop_installers', 'discover_mobile_installers']:
            m = load(name)
            helper = m.check_direct_redirects if 'desktop' in name else m.resolve_latest_redirect
            session = Mock()
            session.get.return_value = Mock(status_code=302, headers={'location': 'https://127.0.0.1/landing'})
            with self.subTest(name=name), patch.object(m.tls_requests, 'Session', return_value=session):
                result = helper(include_history=False)
            rows = result if isinstance(result, list) else [result]
            self.assertTrue(all(row['location'] is None and row.get('error') for row in rows))
            expected_calls = 4 if 'desktop' in name else 1
            self.assertEqual(session.get.call_count, expected_calls)
