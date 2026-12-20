import hashlib
import io
import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import urllib.error

from sonos_firmware import releases


class ReleaseDownloadTests(unittest.TestCase):
    def receipt(self, body):
        return {'release_tag': '-literal-tag', 'release_asset': 'literal[1]*?.bin',
                'bytes': len(body), 'sha256': hashlib.sha256(body).hexdigest()}

    def process(self, command, body, *, running=False):
        output = Path(command[command.index('--output')+1])
        output.write_bytes(body)
        class Process:
            returncode = None if running else 0
            killed = False
            def __enter__(self): return self
            def __exit__(self, *args): return False
            def poll(self): return self.returncode
            def kill(self): self.killed = True; self.returncode = -9
            def wait(self): return self.returncode
        return Process()

    def test_literal_asset_is_verified_before_installation_and_existing_capture_is_reused(self):
        body = b'public fixture'
        with tempfile.TemporaryDirectory() as temporary:
            target = Path(temporary)/'source.bin'
            commands = []
            def download(command, **kwargs):
                commands.append(command)
                return self.process(command, body)
            with patch.object(releases.subprocess, 'Popen', side_effect=download) as process:
                releases.download_verified(self.receipt(body), target, 'owner/repo')
                releases.download_verified(self.receipt(body), target, 'owner/repo')
                process.assert_called_once()
            self.assertEqual(target.read_bytes(), body)
            self.assertIn('--pattern=literal\\[1\\]\\*\\?.bin', commands[0])
            self.assertEqual(commands[0][-2:], ['--', '-literal-tag'])
            self.assertEqual(list(Path(temporary).iterdir()), [target])

    def test_mismatched_body_leaves_no_capture_and_oversized_stream_is_stopped(self):
        for body, running in ((b'wrong', False), (b'too large', True)):
            with self.subTest(running=running), tempfile.TemporaryDirectory() as temporary:
                target = Path(temporary)/'source.bin'
                processes = []
                def download(command, body=body, running=running, processes=processes, **kwargs):
                    process = self.process(command, body, running=running)
                    processes.append(process)
                    return process
                with patch.object(releases.subprocess, 'Popen', side_effect=download):
                    with self.assertRaises(ValueError):
                        releases.download_verified(self.receipt(b'valid'), target, 'owner/repo')
                self.assertFalse(target.exists())
                self.assertEqual(list(Path(temporary).iterdir()), [])
                if running:
                    self.assertTrue(processes[0].killed)

    def test_failed_github_download_is_retryable_source_unavailability(self):
        with tempfile.TemporaryDirectory() as temporary:
            target = Path(temporary)/'source.bin'
            def unavailable(command, **kwargs):
                process = self.process(command, b'incomplete')
                process.returncode = 1
                kwargs['stderr'].write(b'gh: HTTP 503')
                return process
            with patch.object(releases.subprocess, 'Popen', side_effect=unavailable):
                with self.assertRaisesRegex(releases.ReleaseDownloadUnavailable, 'GitHub Release download unavailable: -literal-tag/.*: gh: HTTP 503'):
                    releases.download_verified(self.receipt(b'correct'), target, 'owner/archive')
            self.assertFalse(target.exists())
            self.assertEqual(list(Path(temporary).iterdir()), [])

    def test_an_existing_different_capture_is_never_overwritten(self):
        with tempfile.TemporaryDirectory() as temporary:
            target = Path(temporary)/'source.bin'
            target.write_bytes(b'original')
            with patch.object(releases.subprocess, 'Popen') as process:
                with self.assertRaises(FileExistsError):
                    releases.download_verified(self.receipt(b'new bytes'), target, 'owner/repo')
            process.assert_not_called()
            self.assertEqual(target.read_bytes(), b'original')


class ReleaseUploadTests(unittest.TestCase):
    def test_collection_reconciles_failed_upload_only_if_exact_bytes_are_visible(self):
        body = b'fixture'
        digest = hashlib.sha256(body).hexdigest()
        name = 'fixture.bin'
        capture = {'release_asset': name, 'bytes': len(body), 'sha256': digest}
        asset = {'size': len(body), 'digest': 'sha256:'+digest,
                 'browser_download_url': 'https://example.invalid/fixture'}
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)/name
            path.write_bytes(body)
            for remote, error in (({name: asset}, None), ({}, subprocess.CalledProcessError),
                                  ({name: {**asset, 'digest': 'sha256:'+'0'*64}}, RuntimeError)):
                with (self.subTest(error=error),
                      patch.object(releases, 'remote_assets', side_effect=[{}, remote, remote]),
                      patch.object(releases, 'public_release', return_value={'id': 7}),
                      patch.object(releases, 'upload_streaming', side_effect=subprocess.CalledProcessError(1, ['gh'])),
                      patch.object(releases.time, 'sleep')):
                    if error:
                        with self.assertRaises(error):
                            releases.publish_collection('owner/archive', 'tag', [(path, capture)])
                    else:
                        self.assertEqual(releases.publish_collection('owner/archive', 'tag', [(path, capture)]), remote)

    def test_unconfirmed_upload_does_not_become_success(self):
        name, digest = 'fixture.upd', 'a'*64
        for status, after, error in (
            (1, {}, subprocess.CalledProcessError),
            (0, {}, RuntimeError),
            (1, {name: {'name': name, 'size': 12, 'digest': 'sha256:'+'b'*64,
                        'browser_download_url': 'https://github.com/owner/archive/releases/download/tag/fixture.upd'}},
             RuntimeError),
        ):
            with self.subTest(status=status, after=after), \
                 patch.object(releases, 'remote_assets', side_effect=[{}, after]) as inventory, \
                 patch.object(releases.subprocess, 'run',
                              return_value=subprocess.CompletedProcess(['gh'], status)) as upload:
                with self.assertRaises(error):
                    releases.publish_verified('owner/archive', 'tag', Path(name), 12, digest)
                upload.assert_called_once()
                self.assertEqual(inventory.call_count, 2)


class ReleaseCreationTests(unittest.TestCase):
    def command(self, status, message=''):
        return subprocess.CompletedProcess(['gh'], status, '{"databaseId": 123}', message)

    def test_existing_release_does_not_trigger_creation(self):
        with patch.object(releases.subprocess, 'run', return_value=self.command(0)) as run:
            releases.ensure_release('owner/archive', 'existing', 'Existing', 'Existing')
        run.assert_called_once()
        self.assertEqual(run.call_args.args[0][:4], ['gh', 'release', 'view', 'existing'])

    def test_missing_release_is_created(self):
        with patch.object(releases.subprocess, 'run', side_effect=[
            self.command(1, 'release not found'), self.command(0), self.command(0)]) as run:
            self.assertEqual(releases.ensure_release('owner/archive', 'new', 'New release', 'Note'), 123)
        self.assertEqual([c.args[0][2] for c in run.call_args_list], ['view', 'create', 'view'])

    def test_rate_limit_is_never_a_reason_to_create_an_existing_release(self):
        for error in ('HTTP 403: You have exceeded a secondary rate limit',
                      'HTTP 429: rate limit exceeded', 'HTTP 503: service unavailable'):
            with self.subTest(error=error), patch.object(releases.subprocess, 'run',
                return_value=self.command(1, error)) as run:
                with self.assertRaises(OSError):
                    releases.ensure_release('owner/archive', 'existing', 'Existing', 'Note')
                run.assert_called_once()

    def test_unknown_lookup_failure_is_not_mistaken_for_absence(self):
        with patch.object(releases.subprocess, 'run',
                          return_value=self.command(1, 'authentication rejected')) as run:
            with self.assertRaises(subprocess.CalledProcessError):
                releases.ensure_release('owner/archive', 'unknown', 'Name', 'Note')
            run.assert_called_once()

    def test_racing_release_creation_is_reconciled_against_actual_release(self):
        with patch.object(releases.subprocess, 'run', side_effect=[
            self.command(1, 'release not found'),
            self.command(1, 'tag_name already exists'), self.command(0)]) as run:
            releases.ensure_release('owner/archive', 'existing', 'Existing', 'Note')
        self.assertEqual(run.call_count, 3)


class AnonymousReadThrottleTests(unittest.TestCase):
    """Anonymous REST throttling must not fail a run that can authenticate.

    GitHub reports the primary allowance as 403 and burst/secondary limits as
    429. Only a genuinely absent resource may stay an error.
    """

    GRAPHQL_RELEASE = {'data': {'repository': {'release': {
        'databaseId': 7, 'url': 'https://github.com/owner/archive/releases/tag/fixture',
        'tagName': 'fixture'}}}}

    GRAPHQL_ASSETS = {'data': {'repository': {'release': {'releaseAssets': {
        'nodes': [{'id': 'a1', 'name': 'source.bin', 'size': 10, 'digest': 'sha256:'+'a'*64,
                   'downloadUrl': 'https://github.com/owner/archive/releases/download/fixture/source.bin'}],
        'pageInfo': {'hasNextPage': False, 'endCursor': None}}}}}}

    def test_both_anonymous_throttle_statuses_use_the_authenticated_release_lookup(self):
        for status in (403, 429):
            with self.subTest(status=status), \
                 patch.object(releases.urllib.request, 'urlopen',
                              side_effect=urllib.error.HTTPError('https://api.github.com/fixture',
                                                                 status, 'throttled', {}, None)), \
                 patch.object(releases.subprocess, 'check_output',
                              return_value=json.dumps(self.GRAPHQL_RELEASE)) as client:
                release = releases.public_release('owner/archive', 'fixture')
            self.assertEqual(release['id'], 7)
            self.assertEqual(release['tag_name'], 'fixture')
            client.assert_called_once()


    def test_a_throttled_asset_page_falls_back_before_returning_a_partial_inventory(self):
        first_page = [{'name': f'asset-{i}.bin', 'size': 1, 'digest': 'sha256:'+'a'*64,
                       'browser_download_url': f'https://github.com/owner/archive/releases/download/fixture/asset-{i}.bin'}
                      for i in range(100)]
        responses = [first_page,
                     urllib.error.HTTPError('https://api.github.com/fixture', 429, 'throttled',
                                            {'Retry-After': '30'}, None)]
        def read(request, timeout=None):
            item = responses.pop(0)
            if isinstance(item, Exception):
                raise item
            return io.BytesIO(json.dumps(item).encode())
        with patch.object(releases, 'public_release', return_value={'id': 7}), \
             patch.object(releases.urllib.request, 'urlopen', side_effect=read), \
             patch.object(releases, 'graphql_assets', return_value=[
                 {'name': 'complete.bin', 'size': 1, 'digest': 'sha256:'+'b'*64,
                  'browser_download_url': 'https://github.com/owner/archive/releases/download/fixture/complete.bin'}]) as graphql:
            assets = releases.remote_assets('owner/archive', 'fixture')
        # A page-2 throttle must not be reported as a full 100-asset inventory.
        self.assertEqual(set(assets), {'complete.bin'})
        graphql.assert_called_once_with('owner/archive', 'fixture')
