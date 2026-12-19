"""Independent index traversal and exact archive replay through real publication."""
import gzip
import hashlib
import io
import json
import tempfile
import unittest
import urllib.error
from datetime import timedelta
from pathlib import Path
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from warcio.archiveiterator import ArchiveIterator
from warcio.statusandheaders import StatusAndHeaders
from warcio.warcwriter import WARCWriter
from warcio.exceptions import ArchiveLoadFailed

from sonos_firmware import commoncrawl as cc, archive_index, archive_replay, installers, releases, retry
from tests.apps.test_app_archive import NOW, FakeGitHub

A = 'https://index.commoncrawl.org/CC-MAIN-2020-01-index'
B = 'https://index.commoncrawl.org/CC-MAIN-2021-02-index'
SOURCE = 'https://update.sonos.com/software/Sonos.exe'


def indexed(timestamp='20200101000000', **extra):
    return {'url': SOURCE, 'timestamp': timestamp, 'digest': 'fixture',
            'filename': 'crawl-data/fixture/warc/test.warc.gz', 'offset': '99', 'length': '123', **extra}


def scan_cc(previous, fetch, *, steps=None, now=NOW, **options):
    processed = 0
    def counted(url):
        nonlocal processed
        if 'page=' in url and 'showNumPages' not in url:
            processed += 1
        return fetch(url)
    with patch.object(retry, '_now', return_value=now), \
         patch.object(cc, 'winding_down', side_effect=lambda: steps is not None and processed >= steps):
        return cc.discover(previous, counted, **options)


def scan_archives(previous, fetch, *, steps=None, **options):
    wayback = commoncrawl = 0
    def counted(url):
        nonlocal wayback, commoncrawl
        if url.startswith('https://web.archive.org/'):
            wayback += 1
        elif url.startswith('https://index.commoncrawl.org/') and 'page=' in url and 'showNumPages' not in url:
            commoncrawl += 1
        return fetch(url)
    with patch('sonos_firmware.archive_index.winding_down',
               side_effect=lambda: steps is not None and wayback >= steps), \
         patch.object(cc, 'winding_down',
               side_effect=lambda: steps is not None and commoncrawl >= steps):
        return archive_index.discover_archives(previous, counted, **options)


def discover(previous, fetch, now=NOW, steps=1):
    return scan_cc(previous, fetch, now=now, steps=steps,
                   roots={'sonos.com': 'sonos.com/'}, extensions=('exe',),
                   allowed=installers.official_source)


class CommonCrawlIndexTests(unittest.TestCase):
    def test_many_observed_files_coalesce_into_a_directory_that_discovers_unknown_siblings(self):
        unseen = 'https://update.sonos.com/software/previously-unseen.exe?variant=older'
        requests = []
        def fetch(url):
            requests.append(url)
            if url == cc.REGISTRY:
                return [{'cdx-api': A}]
            query = parse_qs(urlsplit(url).query)
            if query.get('matchType') != ['prefix']:
                return [] if urlsplit(url).hostname == 'web.archive.org' else {'pages': 0}
            self.assertEqual(query['url'], ['update.sonos.com/software/'])
            if urlsplit(url).hostname == 'web.archive.org':
                return [['timestamp', 'original', 'digest'], ['20200101000000', unseen, 'fixture']]
            return {'pages': 1} if 'showNumPages' in query else [indexed(url=unseen)]
        # Only a directory already proven to contain multiple installer URLs
        # justifies another historical search. Arbitrary firmware directories
        # and speculative sibling paths must not produce an index cross-product.
        prior = {'artifacts': {f'https://update.sonos.com/software/known-{i}.exe':
            {'captures': {str(i): {'provider': 'commoncrawl', 'timestamp': '20190101000000',
                'digest': 'known', 'original_url': f'https://update.sonos.com/software/known-{i}.exe',
                'index_url': A+'?url=update.sonos.com/software/&matchType=prefix'}}}
            for i in range(2)}}
        seeds = [f'https://update.sonos.com/software/known-{i}.exe?profile={i}' for i in range(1000)]
        with patch.object(retry, '_now', return_value=NOW):
            result = scan_archives(prior, fetch=fetch, seed_urls=seeds,
                extensions=('exe',), allowed=installers.official_source)
        self.assertNotIn('wayback_directories', result)
        self.assertEqual(len(result['commoncrawl_directories']['query_roots']), 1)
        self.assertIn(unseen, result['artifacts'])
        self.assertEqual(len(result['artifacts'][unseen]['captures']), 1)
        # One archive-only URL already proves a directory can yield distinct
        # records that broad domain searches missed. Do not require two hits.
        prior['artifacts'].pop('https://update.sonos.com/software/known-1.exe')
        with patch.object(retry, '_now', return_value=NOW):
            one = scan_archives(prior, fetch=fetch, seed_urls=seeds,
                                extensions=('exe',), allowed=installers.official_source)
        self.assertEqual(len(one['commoncrawl_directories']['query_roots']), 1)
        self.assertIn(unseen, one['artifacts'])


    def test_unproductive_firmware_directory_queries_are_discarded_without_losing_captures(self):
        # A known Wayback capture does not prove that Common Crawl ever
        # indexed another installer in that firmware campaign directory.
        source = 'https://update.sonos.com/firmware/Prod/one/example.exe'
        obsolete = 'update.sonos.com/firmware/Prod/one/'
        observed = {'timestamp': '20200101000000', 'digest': 'saved',
                    'index_url': 'https://web.archive.org/cdx?url='+obsolete+'&matchType=exact',
                    'original_url': source}
        previous = {'artifacts': {source: {'captures': {'saved': observed}}},
                    'wayback_directories': {'query_roots': {'obsolete': obsolete}},
                    'commoncrawl_directories': {
                        'query_roots': {'obsolete': obsolete},
                        'queries': {A+'|'+obsolete: {'status': 'failed',
                            'error': 'Remote end closed connection without response'}}}}
        calls = []
        def fetch(url):
            calls.append(url)
            if url == cc.REGISTRY:
                return [{'cdx-api': A}]
            return {'pages': 0} if 'showNumPages' in url else []
        with patch.object(retry, '_now', return_value=NOW):
            result = scan_archives(previous, fetch=fetch, seed_urls=[source],
                                   extensions=('exe',), allowed=installers.official_source)
        self.assertEqual(result['artifacts'][source]['captures']['saved'], observed)
        self.assertNotIn('wayback_directories', result)
        self.assertEqual(result['commoncrawl_directories']['queries'], {})
        self.assertFalse(any('matchType=prefix' in url for url in calls))
        self.assertTrue(any('matchType=domain' in url for url in calls))
        self.assertEqual(result['errors'], [])

    def test_provider_rate_limit_blocks_directory_queries_and_survives_lane_rotation(self):
        requests = []
        def fetch(url):
            requests.append(url)
            if url == cc.REGISTRY:
                return [{'cdx-api': A}]
            raise urllib.error.HTTPError(url, 429, 'later', {'Retry-After': '7200'}, None)
        with patch.object(retry, '_now', return_value=NOW):
            first = scan_archives({}, fetch=fetch, steps=2,
                seed_urls=[SOURCE], extensions=('exe',), allowed=installers.official_source)
            self.assertFalse(any('matchType=prefix' in url for url in requests))
            requests.clear()
            second = scan_archives(first, fetch=fetch, steps=1,
                extensions=('exe',), allowed=installers.official_source)
            third = scan_archives(second, fetch=fetch, steps=1,
                extensions=('exe',), allowed=installers.official_source)
        self.assertEqual(requests, [])
        self.assertEqual(third['wayback']['index_retry'], first['wayback']['index_retry'])


    def test_unavailable_commoncrawl_host_does_not_bombard_other_queries(self):
        roots = {'sonos.com': 'sonos.com/', 'firmware': 'update.sonos.com/software/'}
        allowed = installers.official_source
        for error_type in (429, 503, 'connection-reset'):
            with self.subTest(error_type=error_type):
                calls = []
                offline = True
                def fetch(url):
                    calls.append(url)
                    if url == cc.REGISTRY:
                        return [{'cdx-api': A}, {'cdx-api': B}]
                    if offline:
                        if error_type == 'connection-reset':
                            raise ConnectionResetError('index host closed the connection')
                        raise urllib.error.HTTPError(url, error_type, 'index temporarily unavailable', {}, None)
                    return {'pages': 0} if 'showNumPages' in url else []
                first = scan_cc({}, fetch, now=NOW, roots=roots,
                                extensions=('exe',), allowed=allowed)
                self.assertEqual(len([url for url in calls if url != cc.REGISTRY]), 1)
                self.assertEqual(first['pending_queries'], 4)
                self.assertEqual(sum(r.get('status') == 'failed' for r in first['queries'].values()), 1)
                self.assertTrue(first['host_retry']['next_attempt_at'])
                calls.clear()
                second = scan_cc(first, fetch, now=NOW + timedelta(minutes=30),
                                 roots=roots, extensions=('exe',), allowed=allowed)
                self.assertEqual(calls, [])
                self.assertEqual(second['pending_queries'], 4)
                offline = False
                calls.clear()
                third = scan_cc(second, fetch, now=NOW+timedelta(hours=2),
                                roots=roots, extensions=('exe',), allowed=allowed)
                self.assertEqual(third['pending_queries'], 0)
                self.assertEqual(third['status'], 'ok')
                self.assertNotIn('host_retry', third)
                self.assertEqual(sum(r['status'] == 'complete' for r in third['queries'].values()), 4)

    def test_bad_gateway_and_bad_request_remain_query_specific_not_shared_host_outage(self):
        roots = {'broken': 'update.sonos.com/software/', 'good': 'sonos.com/'}
        calls = []
        def fetch(url):
            if url == cc.REGISTRY:
                return [{'cdx-api': A}]
            calls.append(url)
            if parse_qs(urlsplit(url).query).get('url') == ['update.sonos.com/software/']:
                raise urllib.error.HTTPError(url, 400, 'bad query', {}, None)
            return {'pages': 0} if 'showNumPages' in url else []
        for status_code in (400, 502, 504):
            with self.subTest(status_code=status_code):
                calls.clear()
                def fetch_error(url):
                    try:
                        return fetch(url)
                    except urllib.error.HTTPError as error:
                        error.close()
                        raise urllib.error.HTTPError(url, status_code, 'query unavailable', {}, None) from None
                result = scan_cc({}, fetch_error, now=NOW, roots=roots,
                                 extensions=('exe',), allowed=installers.official_source)
                self.assertEqual(len(calls), 2)
                self.assertNotIn('host_retry', result)
                self.assertEqual(result['pending_queries'], 1)
                self.assertEqual(sorted(row.get('status') for row in result['queries'].values()),
                                 ['complete', 'failed'])

    def test_commoncrawl_outage_does_not_block_wayback_or_independent_archive(self):
        calls = []
        def fetch(url):
            calls.append(url)
            if url == cc.REGISTRY:
                return [{'cdx-api': A}]
            if url.startswith(A):
                raise urllib.error.HTTPError(url, 503, 'index unavailable', {}, None)
            if url.startswith('https://web.archive.org/'):
                return [['timestamp', 'original', 'digest'],
                        ['20200101000000', SOURCE, 'INDEPENDENTCAPTURE']]
            self.fail(url)
        with patch.object(retry, '_now', return_value=NOW):
            state = scan_archives({}, fetch, seed_urls=[SOURCE],
                                  extensions=('exe',), allowed=installers.official_source)
        self.assertIn(SOURCE, state['artifacts'])
        self.assertTrue(any(row['timestamp'] == '20200101000000'
                            for row in state['artifacts'][SOURCE]['captures'].values()))
        self.assertTrue(state['commoncrawl']['host_retry']['next_attempt_at'])
        self.assertNotIn('host_retry', state['commoncrawl_directories'])
        self.assertEqual(len([url for url in calls if url.startswith(A)]), 1)
        self.assertTrue(any(url.startswith('https://web.archive.org/') for url in calls))

    def test_wayback_host_failure_does_not_block_commoncrawl_provider(self):
        calls = []
        def fetch(url):
            calls.append(url)
            if url == cc.REGISTRY:
                return [{'cdx-api': A}]
            if url.startswith('https://web.archive.org/'):
                raise urllib.error.HTTPError(url, 503, 'wayback service unavailable', {}, None)
            return {'pages': 0} if 'showNumPages' in url else []
        with patch.object(retry, '_now', return_value=NOW):
            state = scan_archives({}, fetch, seed_urls=[SOURCE],
                                  extensions=('exe',), allowed=installers.official_source)
        self.assertTrue(state['wayback']['index_retry']['next_attempt_at'])
        self.assertTrue(state['commoncrawl']['queries'])
        self.assertEqual(set(row['status'] for row in state['commoncrawl']['queries'].values()),
                         {'complete'})
        self.assertTrue(any(url.startswith(A) for url in calls))

    def test_programming_error_is_not_recorded_as_upstream_unavailability(self):
        def fetch(url):
            if url == cc.REGISTRY:
                return [{'cdx-api': A}]
            raise TypeError('broken index adapter')
        with self.assertRaisesRegex(TypeError, 'broken index adapter'):
            scan_cc({}, fetch, now=NOW,
                    roots={'sonos.com': 'sonos.com/'}, extensions=('exe',),
                    allowed=installers.official_source)
        with self.assertRaisesRegex(TypeError, 'broken index adapter'):
            archive_index.discover_sources({}, fetch=lambda url: (_ for _ in ()).throw(
                TypeError('broken index adapter')),
                roots={'sonos.com': 'sonos.com/'}, extensions=('exe',),
                allowed=installers.official_source)

    def test_collection_and_page_cursors_resume_without_download_lists_or_line_limits(self):
        calls = []
        def fetch(url):
            calls.append(url)
            if url == cc.REGISTRY:
                return [{'cdx-api': A}, {'cdx-api': B}]
            query = parse_qs(urlsplit(url).query)
            self.assertNotIn('limit', query)
            self.assertNotIn('pageSize', query)
            if 'showNumPages' in query:
                return {'pages': 2 if url.startswith(A) else 1}
            return [indexed('20200101000000' if query['page'] == ['0'] else '20210101000000')]
        state = discover({}, fetch)
        self.assertEqual(state['pending_queries'], 1)
        state = discover(json.loads(json.dumps(state)), fetch)
        self.assertEqual(state['pending_queries'], 1)
        state = discover(json.loads(json.dumps(state)), fetch)
        self.assertEqual(state['status'], 'ok')
        self.assertEqual(len(state['artifacts'][SOURCE]['captures']), 2)
        self.assertEqual(state['artifacts'][SOURCE]['filename'], 'Sonos.exe')
        self.assertEqual(sum(url == cc.REGISTRY for url in calls), 1)
        self.assertTrue(any(url.startswith(A) and parse_qs(urlsplit(url).query).get('page') == ['1'] for url in calls))


    def test_completed_historical_crawls_stay_finished_and_new_collections_are_queried(self):
        calls = []
        current = [A]
        def fetch(url):
            calls.append(url)
            if url == cc.REGISTRY:
                return [{'cdx-api': name} for name in current]
            return {'pages': 0} if 'showNumPages' in url else []
        roots = {'sonos.com': 'sonos.com/'}
        first = scan_cc({}, fetch, now=NOW, roots=roots,
                        extensions=('exe',), allowed=installers.official_source)
        self.assertEqual(first['status'], 'ok')
        calls.clear()
        current.append(B)
        later = scan_cc(first, fetch, now=NOW+timedelta(days=8), roots=roots,
                        extensions=('exe',), allowed=installers.official_source)
        self.assertEqual(later['status'], 'ok')
        self.assertFalse(any(url.startswith(A) for url in calls))
        self.assertTrue(any(url.startswith(B) for url in calls))
        self.assertEqual(len(later['queries']), 2)
        calls.clear()
        unchanged = scan_cc(later, fetch, now=NOW+timedelta(days=30), roots=roots,
                            extensions=('exe',), allowed=installers.official_source)
        self.assertEqual(unchanged['status'], 'ok')
        self.assertFalse(any(url.startswith((A, B)) for url in calls))
        calls.clear()
        changed_filter = scan_cc(unchanged, fetch, now=NOW+timedelta(days=31), roots=roots,
                                 extensions=('exe', 'dmg'), allowed=installers.official_source)
        self.assertEqual(changed_filter['status'], 'ok')
        self.assertTrue(any(url.startswith(A) for url in calls))
        self.assertTrue(any(url.startswith(B) for url in calls))

    def test_malformed_page_retains_valid_rows_and_retries_same_page(self):
        bad = True
        calls = []
        def fetch(url):
            calls.append(url)
            if url == cc.REGISTRY:
                return [{'cdx-api': A}]
            if 'showNumPages' in url:
                return {'pages': 1}
            return [indexed(), {'invalid': True}] if bad else indexed()
        first = discover({}, fetch)
        self.assertIn(SOURCE, first['artifacts'])
        self.assertEqual(first['pending_queries'], 1)
        bad = False
        second = discover(first, fetch, now=NOW+timedelta(hours=2))
        self.assertEqual(second['status'], 'ok')
        self.assertEqual(sum('showNumPages' in url for url in calls), 1)


def warc(body=b'MZ synthetic installer', source=SOURCE, date='2020-01-01T00:00:00Z', extra=None, encoded=False):
    output = io.BytesIO()
    writer = WARCWriter(output, gzip=True)
    payload = gzip.compress(body) if encoded else body
    headers = [('Content-Type', 'application/octet-stream'), ('Content-Length', str(len(payload)))]
    if encoded:
        headers.append(('Content-Encoding', 'gzip'))
    record = writer.create_warc_record(source, 'response', payload=io.BytesIO(payload),
        http_headers=StatusAndHeaders('200 OK', headers, protocol='HTTP/1.1'),
        warc_headers_dict={'WARC-Date': date, **(extra or {})})
    writer.write_record(record)
    data = output.getvalue()
    digest = next(ArchiveIterator(io.BytesIO(data))).rec_headers.get_header('WARC-Payload-Digest')
    capture = {'provider': 'commoncrawl', 'timestamp': '20200101000000', 'original_url': SOURCE,
        'filename': 'crawl-data/fixture/warc/test.warc.gz', 'offset': '99', 'length': str(len(data)),
        'digest': digest.partition(':')[2]}
    return data, capture


class Response(io.BytesIO):
    status = 206
    def __init__(self, data, capture, **headers):
        super().__init__(data)
        self.url = cc.capture_url(capture)
        self.headers = {'Content-Range': f'bytes 99-{98+int(capture["length"])}/1000000', **headers}
    def geturl(self):
        return self.url


class CommonCrawlReplayTests(unittest.TestCase):
    def replay(self, data, capture, response=None):
        response = response or Response(data, capture)
        with patch.object(cc.urllib.request, 'build_opener') as opener:
            opener.return_value.open.return_value = response
            with archive_replay.open_capture(SOURCE, capture, allowed=installers.official_source) as result:
                body, headers = result.read(), result.headers
            request = opener.return_value.open.call_args.args[0]
            self.assertEqual(request.get_header('Range'), f'bytes=99-{98+int(capture["length"])}')
        self.assertTrue(response.closed)
        return body, headers

    def test_exact_record_and_http_gzip_payload_are_verified(self):
        for encoded in (False, True):
            with self.subTest(encoded=encoded):
                data, capture = warc(encoded=encoded)
                body, headers = self.replay(data, capture)
                self.assertEqual(body, b'MZ synthetic installer')
                self.assertEqual(int(headers['Content-Length']), len(body))


    def test_old_arc_without_warc_digest_verifies_index_and_original_length(self):
        import base64
        body = b'MZ exact binary contents with original SHA-1 evidence'
        def arc_capture(declared_length=None):
            original_length = len(body) if declared_length is None else declared_length
            headers = (b'HTTP/1.1 200 OK\r\nContent-Type: application/octet-stream\r\n'
                       b'Content-Length: '+str(original_length).encode()+b'\r\n\r\n')
            payload = headers+body
            arc = (f'{SOURCE} 0.0.0.0 20200101000000 application/octet-stream {len(payload)}\n'.encode()
                   + payload + b'\n')
            encoded = gzip.compress(arc)
            digest = base64.b32encode(hashlib.sha1(body).digest()).decode().rstrip('=')
            capture = {'provider': 'commoncrawl', 'timestamp': '20200101000000',
                       'original_url': SOURCE, 'filename': 'crawl-002/example.arc.gz',
                       'offset': '99', 'length': str(len(encoded)), 'digest': digest}
            return encoded, capture
        full, record = arc_capture()
        result, _ = self.replay(full, record)
        self.assertEqual(result, body)
        with self.assertRaisesRegex(ValueError, 'index and record payload digests differ'):
            self.replay(full, {**record, 'digest': 'WRONGSHA1HASH'})
        partial, record = arc_capture(declared_length=len(body)+50)
        with self.assertRaisesRegex(archive_replay.IncompleteCapture, 'original Content-Length'):
            self.replay(partial, record)

    def test_explicit_warc_truncation_is_negative_capture_evidence(self):
        data, capture = warc(extra={'WARC-Truncated': 'length'})
        with self.assertRaises(archive_replay.IncompleteCapture):
            self.replay(data, capture)

    def test_wrong_record_identity_timestamp_truncation_and_digest_are_rejected(self):
        examples = [warc(source=SOURCE.replace('Sonos.exe', 'another.exe')),
                    warc(date='2021-01-01T00:00:00Z'), warc(extra={'WARC-Truncated': 'length'})]
        data, capture = warc()
        examples.append((data, {**capture, 'digest': 'not-the-indexed-digest'}))
        corrupt = gzip.decompress(data).replace(b'MZ synthetic installer', b'MZ corrupted installer')
        changed = gzip.compress(corrupt)
        examples.append((changed, {**capture, 'length': str(len(changed))}))
        for data, capture in examples:
            with self.subTest(capture=capture), self.assertRaises((ValueError, ArchiveLoadFailed)):
                self.replay(data, capture)

    def test_ignored_range_wrong_range_and_short_response_are_rejected(self):
        data, capture = warc()
        ignored = Response(data, capture)
        ignored.status = 200
        for response in (ignored, Response(data, capture, **{'Content-Range': 'bytes 0-1/2'}), Response(data[:-1], capture)):
            with self.subTest(response=response), self.assertRaises(ValueError):
                self.replay(data, capture, response)


    def test_native_capture_bootstraps_the_actual_installer_publisher(self):
        from tests.apps.test_installer_history import pe_installer

        body = pe_installer(b'Common Crawl installer payload')
        data, capture = warc(body)
        github = FakeGitHub()
        index = {'status': 'ok', 'errors': [], 'artifacts': {SOURCE: {'captures': {'native': capture}}}}
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            with patch.object(installers, 'discover_sources', return_value=index), \
                 patch.object(cc.urllib.request, 'build_opener') as opener, \
                 patch.object(releases, 'remote_assets', side_effect=github.assets), \
                 patch.object(releases.subprocess, 'run', side_effect=github.command):
                opener.return_value.open.return_value = Response(data, capture)
                result = installers.archive_history(root, root/'work', 'fresh/archive', 'desktop', )
            self.assertEqual(result['artifact_total'], 1)
            self.assertEqual(github.uploads[0][3], body)
            receipt = json.loads((root/'data/apps/desktop-archive.json').read_text())
            observed = receipt['artifacts'][0]['acquisitions'][0]
            self.assertEqual(observed['acquisition_id'], 'commoncrawl:native')
            self.assertEqual(observed['archive_capture'], capture)
            self.assertNotIn('wayback_timestamp', observed)


if __name__ == '__main__':
    unittest.main()
