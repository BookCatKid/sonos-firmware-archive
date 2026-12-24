"""Exercise app capture through acquisition, retry and real publication helpers."""
import hashlib
import json
import subprocess
from dataclasses import replace
import tempfile
import unittest
import urllib.error
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from sonos_firmware import apk, installers, releases, retry
from sonos_firmware.app_archive import AppSource, preserve

NOW = datetime(2026, 1, 1, tzinfo=timezone.utc)


class FakeGitHub:
    def __init__(self):
        self.releases = {}
        self.uploads = []
        self.lose_upload_response = False
        self.inventory_failure = None

    def assets(self, repo, tag):
        if self.inventory_failure:
            error, self.inventory_failure = self.inventory_failure, None
            raise error
        if (repo, tag) not in self.releases:
            raise urllib.error.HTTPError('https://api.github.com/fixture', 404, 'missing', {}, None)
        return self.releases[(repo, tag)]

    def matching_tags(self, repo, prefix):
        return [tag for owner, tag in self.releases if owner == repo and tag.startswith(prefix)]

    def public_release(self, repo, tag):
        self.assets(repo, tag)
        return {'id': tag}

    def upload_streaming(self, repo, release_id, name, path):
        assert name == path.name
        self.command(['gh', 'release', 'upload', release_id, str(path), '--repo', repo])
        return self.releases[(repo, release_id)][name]

    def command(self, command, **kwargs):
        assert command[:2] == ['gh', 'release']
        repo = command[command.index('--repo') + 1]
        tag, operation = command[3], command[2]
        if operation == 'view':
            exists = (repo, tag) in self.releases
            return SimpleNamespace(returncode=0 if exists else 1,
                                   stderr='' if exists else 'release not found',
                                   stdout=json.dumps({'databaseId': tag}) if exists else '')
        if operation == 'create':
            self.releases[(repo, tag)] = {}
        elif operation == 'upload':
            path = Path(command[4])
            data = path.read_bytes()
            self.releases[(repo, tag)][path.name] = {
                'size': len(data), 'digest': 'sha256:' + hashlib.sha256(data).hexdigest(),
                'browser_download_url': f'https://github.com/{repo}/releases/download/{tag}/{path.name}',
            }
            self.uploads.append((repo, tag, path.name, data))
            if self.lose_upload_response:
                self.lose_upload_response = False
                raise TimeoutError('upload response lost after GitHub stored the asset')
        else:
            raise AssertionError(operation)
        return SimpleNamespace(returncode=0)


class AppArchiveTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.discovery = self.root / 'discovery.json'
        self.receipt = self.root / 'archive.json'
        self.github = FakeGitHub()
        self.data = {}
        self.acquired = []
        self.paths = []
        self.source = AppSource(self.acquire, lambda c: ('apps-' + c['platform'], 'Fixture apps'), 'Fixture', 'windows')
        self.addCleanup(patch.stopall)
        patch.object(releases, 'remote_assets', side_effect=self.github.assets).start()
        patch.object(releases.subprocess, 'run', side_effect=self.github.command).start()

    def candidate(self, name='Sonos_1.exe', **extra):
        return {'url': 'https://update-software.sonos.com/software/pc/' + name,
                'family': 's2', 'platform': 'windows', 'version': '1', 'sources': ['fixture'], **extra}

    def acquire(self, candidate, destination):
        url = candidate['url']
        self.acquired.append(url)
        self.paths.append(destination)
        data = self.data.get(candidate.get('acquisition_id', url), b'MZ offline installer fixture')
        if isinstance(data, Exception):
            raise data
        destination.write_bytes(data)
        return url

    def run_archive(self, candidates=None, *, now=NOW, repo='owner/repo', work_units=None):
        if candidates is not None:
            self.discovery.write_text(json.dumps({'candidates': candidates}))
        checked = 0
        def winding_down():
            nonlocal checked
            checked += 1
            return work_units is not None and checked > work_units
        with patch.object(retry, '_now', return_value=now), \
             patch('sonos_firmware.app_archive.winding_down', side_effect=winding_down):
            return preserve(self.source, self.discovery, self.receipt, repo, root=self.root)

    def test_empty_archive_bootstraps_and_cleans_worker_payloads(self):
        candidate = self.candidate()
        self.assertFalse(self.receipt.exists())
        result = self.run_archive([candidate])
        self.assertEqual(result['artifact_total'], 1)
        self.assertEqual(result['status'], 'ok')
        self.assertEqual(self.acquired, [candidate['url']])
        self.assertTrue(all(not path.exists() for path in self.paths))
        self.assertEqual(len(self.github.uploads), 1)
        self.assertEqual(result['artifacts'][0]['sha256'], hashlib.sha256(self.github.uploads[0][3]).hexdigest())

    def test_direct_404_is_negative_evidence_not_a_failed_archive(self):
        candidate = self.candidate('speculative-sibling.exe', sources=['derived-cross-platform'])
        self.data[candidate['url']] = urllib.error.HTTPError(candidate['url'], 404, 'Not Found', {}, None)
        first = self.run_archive([candidate])
        self.assertEqual(first['status'], 'ok')
        self.assertEqual(first['errors'], [])
        self.assertEqual(first['gap_total'], 0)
        self.assertEqual(first['not_found_total'], 1)
        observed = first['source_observations']['owner/repo'][candidate['url']]
        self.assertEqual(observed['status'], 'not-found')
        self.assertEqual(observed['http_status'], 404)
        self.assertNotIn('error', observed)
        second = self.run_archive(now=NOW+timedelta(days=6))
        self.assertEqual(second['attempted_this_run'], 0)
        self.data.pop(candidate['url'])
        recovered = self.run_archive(now=NOW+timedelta(days=8))
        self.assertEqual(recovered['artifact_total'], 1)
        self.assertEqual(recovered['not_found_total'], 0)
        self.assertEqual(recovered['status'], 'ok')

    def test_rejected_historical_apk_remains_failed_with_long_retry(self):
        candidate = self.candidate('legacy.apk', platform='fireos-android-apk')
        self.source = replace(self.source, inspect=installers.inspect_mobile, inspection_revision='fixture')
        error = subprocess.CalledProcessError(1, ['verify-apk', 'fixture.apk'],
                                              output='verified=false\nv1=false\n')
        with patch.object(apk.subprocess, 'check_output', side_effect=error):
            first = self.run_archive([candidate])
            retry_record = first['source_observations']['owner/repo'][candidate['url']]
            self.assertEqual(first['artifact_total'], 0)
            self.assertEqual(first['status'], 'partial')
            self.assertEqual(retry_record['status'], 'failed')
            self.assertEqual(retry_record['error'], 'APKSignatureVerificationFailed')
            self.assertEqual(retry_record['next_attempt_at'], (NOW+timedelta(days=7)).isoformat())
            self.assertEqual(self.run_archive(now=NOW+timedelta(days=6))['attempted_this_run'], 0)
            self.assertEqual(self.run_archive(now=NOW+timedelta(days=7))['attempted_this_run'], 1)
            self.assertEqual(self.github.uploads, [])
        # A verifier execution failure and a mutable current URL keep ordinary retries.
        for name, current, output in [('broken-tool.apk', False, ''), ('current.apk', True, 'verified=false')]:
            other = self.candidate(name, platform='fireos-android-apk', current=current)
            with patch.object(apk.subprocess, 'check_output', side_effect=subprocess.CalledProcessError(
                    1, ['verify-apk', 'fixture.apk'], output=output)):
                result = self.run_archive([other])
            row = result['source_observations']['owner/repo'][other['url']]
            self.assertEqual(row['next_attempt_at'], (NOW+timedelta(hours=1)).isoformat())

    def test_existing_404_gaps_migrate_to_negative_observations_without_losing_urls(self):
        candidate = self.candidate('missing.exe', sources=['derived-cross-platform'])
        previous = {**candidate, 'reason': 'HTTP Error 404: Not Found',
                    'checked_at': NOW.isoformat()}
        recorded = {'schema_version': 1, 'artifacts': [], 'gaps': [previous],
                    'source_observations': {'owner/repo': {candidate['url']: {
                        'candidate': candidate, 'status': 'failed',
                        'error': 'HTTP Error 404: Not Found',
                        'checked_at': NOW.isoformat(),
                        'next_attempt_at': (NOW+timedelta(days=7)).isoformat()}}}}
        self.receipt.write_text(json.dumps(recorded))
        first = self.run_archive([candidate], now=NOW+timedelta(days=1))
        self.assertEqual(first['attempted_this_run'], 0)
        self.assertEqual(first['not_found_total'], 1)
        self.assertEqual(first['errors'], [])
        self.assertEqual(first['gaps'], [])
        self.assertEqual(first['source_observations']['owner/repo'][candidate['url']]['candidate']['url'],
                         candidate['url'])
        self.assertEqual(first['source_observations']['owner/repo'][candidate['url']]['next_attempt_at'],
                         recorded['source_observations']['owner/repo'][candidate['url']]['next_attempt_at'])

    def test_archived_404_is_not_a_negative_direct_source_observation(self):
        candidate = self.candidate('archived.exe', acquisition_id='wayback:fixture',
                                   archive_capture={'provider': 'wayback'})
        self.data['wayback:fixture'] = urllib.error.HTTPError(candidate['url'], 404, 'Not Found', {}, None)
        result = self.run_archive([candidate])
        self.assertEqual(result['gap_total'], 1)
        self.assertEqual(result['not_found_total'], 0)
        self.assertEqual(result['source_observations']['owner/repo']['wayback:fixture']['status'],
                         'failed')

    def test_discovery_lookup_failures_are_not_duplicated_in_the_archive(self):
        self.discovery.write_text(json.dumps({'status': 'partial', 'errors': [
            {'url': 'https://index.commoncrawl.org/fixture-1', 'error': 'HTTP 503'},
            {'url': 'https://index.commoncrawl.org/fixture-2', 'error': 'timeout'}],
            'candidates': []}))
        result = self.run_archive()
        self.assertEqual(result['status'], 'partial')
        self.assertEqual(result['discovery_status'], 'partial')
        self.assertEqual(result['discovery_error_total'], 2)
        self.assertEqual(result['errors'], [])
        self.assertEqual(result['pending_total'], 0)

    def test_source_retry_after_survives_restart_and_defers_new_urls_on_the_same_host(self):
        first, peer = self.candidate(), self.candidate('peer.exe')
        self.data[first['url']] = urllib.error.HTTPError(first['url'], 429, 'retry later', {'Retry-After': '75'}, None)
        self.run_archive([first])
        waiting = self.run_archive([first, peer], now=NOW+timedelta(seconds=74))
        self.assertEqual(waiting['attempted_this_run'], 0)
        self.assertEqual(self.acquired, [first['url']])
        self.data.clear()
        resumed = self.run_archive(now=NOW+timedelta(seconds=76))
        self.assertEqual(resumed['artifact_total'], 1)
        self.assertEqual(set(self.acquired), {first['url'], peer['url']})

    def test_publication_retry_after_does_not_contact_sources_early(self):
        first, peer = self.candidate(), self.candidate('peer.exe')
        self.github.inventory_failure = urllib.error.HTTPError('https://api.github.com/fixture', 429,
            'retry later', {'Retry-After': '75'}, None)
        self.run_archive([first])
        waiting = self.run_archive([first, peer], now=NOW+timedelta(seconds=74))
        self.assertEqual(waiting['attempted_this_run'], 0)
        self.assertEqual(self.acquired, [first['url']])
        resumed = self.run_archive(now=NOW+timedelta(seconds=76))
        self.assertEqual(resumed['status'], 'ok')


    def test_inspection_failure_prevents_publication_and_respects_backoff(self):
        from dataclasses import replace
        from unittest.mock import Mock
        inspect = Mock(side_effect=ValueError('bad APK signature'))
        self.source = replace(self.source, inspect=inspect, inspection_revision='first')
        first = self.run_archive([self.candidate()])
        self.assertEqual(first['artifact_total'], 0)
        self.assertEqual(self.github.releases, {})
        self.assertIn('bad APK signature', first['errors'][0]['error'])
        again = self.run_archive()
        self.assertEqual(again['attempted_this_run'], 0)
        self.assertEqual(inspect.call_count, 1)


    def test_inspected_upload_response_loss_recovers_without_another_inspection(self):
        from dataclasses import replace
        from unittest.mock import Mock
        inspect = Mock(return_value={'verified': True})
        self.source = replace(self.source, inspect=inspect, inspection_revision='first')
        self.github.lose_upload_response = True
        failed = self.run_archive([self.candidate()])
        self.assertEqual(failed['artifact_total'], 0)
        self.assertEqual(inspect.call_count, 1)
        result = self.run_archive(now=NOW+timedelta(hours=2))
        self.assertEqual(result['artifact_total'], 1)
        self.assertTrue(result['artifacts'][0]['verification']['verified'])
        self.assertEqual(inspect.call_count, 1)
        self.assertEqual(len(self.acquired), 1)

    def test_old_pending_publication_cannot_bypass_new_inspection(self):
        from dataclasses import replace
        from unittest.mock import Mock
        self.github.lose_upload_response = True
        self.assertEqual(self.run_archive([self.candidate()])['artifact_total'], 0)
        inspect = Mock(side_effect=ValueError('inspection failed'))
        self.source = replace(self.source, inspect=inspect, inspection_revision='first')
        result = self.run_archive()
        self.assertEqual(result['artifact_total'], 0)
        self.assertEqual(inspect.call_count, 1)
        self.assertEqual(len(self.github.uploads), 1)


    def test_publication_recovery_failure_does_not_hide_fresh_sources(self):
        old = {'repository': 'owner/repo', 'candidate': self.candidate('old.exe'),
               'sha256': 'a'*64, 'bytes': 10, 'release_tag': 'missing-old', 'release_asset': 'old.exe',
               'checked_at': '2000-01-01T00:00:00+00:00'}
        self.receipt.write_text(json.dumps({'schema_version': 1, 'artifacts': [], 'unpublished_captures': [old]}))
        fresh = self.candidate('new.exe')
        first = self.run_archive([fresh], work_units=1)
        self.assertEqual(first['attempted_this_run'], 1)
        self.assertEqual(first['artifact_total'], 1)
        self.assertEqual(self.acquired, [fresh['url']])
        second = self.run_archive([fresh], now=NOW+timedelta(days=2), work_units=1)
        self.assertEqual(second['attempted_this_run'], 1)
        self.assertEqual(second['artifact_total'], 1)
        self.assertEqual(self.acquired, [fresh['url']])
        third = self.run_archive([], now=NOW+timedelta(days=4), work_units=1)
        self.assertEqual(third['unpublished_captures'][0]['consecutive_failures'], 2)
        self.assertEqual(len(self.acquired), 1)


    def test_timestamped_captures_at_same_url_remain_distinct_queued_acquisitions(self):
        rows = [self.candidate(acquisition_id='wayback:old'), self.candidate(acquisition_id='wayback:new')]
        self.data.update({'wayback:old': b'MZ older captured installer', 'wayback:new': b'MZ newer captured installer'})
        result = self.run_archive(rows)
        self.assertEqual(result['artifact_total'], 2)
        self.assertEqual(set(result['source_observations']['owner/repo']), {'wayback:old', 'wayback:new'})
        self.assertEqual({row['acquisitions'][0]['acquisition_id'] for row in result['artifacts']},
                         {'wayback:old', 'wayback:new'})
        self.assertEqual(len(self.github.uploads), 2)


    def test_same_bytes_at_different_urls_are_verified_before_aliasing(self):
        one, two = self.candidate('one.exe'), self.candidate('two.exe', version='2')
        result = self.run_archive([one, two])
        self.assertEqual(self.acquired, [one['url'], two['url']])
        self.assertEqual(len(self.github.uploads), 1)
        self.assertEqual(result['artifact_total'], 1)
        self.assertEqual(set(result['artifacts'][0]['source_urls']), {one['url'], two['url']})
        self.assertEqual(result['artifacts'][0]['versions'], ['1', '2'])


    def test_lost_upload_response_recovers_from_remote_without_original_source(self):
        candidate = self.candidate()
        self.github.lose_upload_response = True
        result = self.run_archive([candidate])
        self.assertEqual(result['artifact_total'], 0)
        self.assertEqual(result['status'], 'partial')
        pending = result['source_observations']['owner/repo'][candidate['url']]['pending_publication']
        self.assertEqual(pending['sha256'], hashlib.sha256(self.github.uploads[0][3]).hexdigest())
        self.data[candidate['url']] = OSError('source URL is now unavailable')
        result = self.run_archive([], now=NOW + timedelta(hours=2))
        self.assertEqual(result['artifact_total'], 1)
        self.assertEqual(result['status'], 'ok')
        self.assertEqual(len(self.acquired), 1)
        self.assertEqual(len(self.github.uploads), 1)


    def test_old_mutable_homebrew_url_reconciles_verified_sha_without_fake_download(self):
        historical_url = 'https://www.sonos.com/en/redir/controller_software_mac2'
        # The original file is already verified and published under an
        # unclassified campaign family, as some production captures are.
        original = self.candidate('Sonos_73.0-42060.dmg', family='unknown', platform='macos')
        first = self.run_archive([original])
        digest = first['artifacts'][0]['sha256']
        old = {'url': historical_url, 'version': '15.5', 'family': 's2',
               'platform': 'macos', 'expected_sha256': digest,
               'acquisition_id': 'package-metadata:historic-commit',
               'sources': ['homebrew-history:historic-commit:Casks/sonos.rb']}
        self.data[old['acquisition_id']] = AssertionError('mutable URL must never be re-downloaded')
        self.discovery.write_text(json.dumps({'candidates': [old]}))
        self.receipt_data = json.loads(self.receipt.read_text())
        self.receipt_data['source_observations']['owner/repo'][old['acquisition_id']] = {
            'candidate': old, 'status': 'failed', 'error': 'installer SHA-256 does not match',
            'checked_at': NOW.isoformat(),
            'next_attempt_at': (NOW+timedelta(days=7)).isoformat()}
        self.receipt_data['gaps'] = [{**old, 'reason': 'installer SHA-256 does not match'}]
        self.receipt.write_text(json.dumps(self.receipt_data))
        # The successful *different-source* publication is new evidence,
        # so this metadata reconciliation must not wait seven days.
        result = self.run_archive([old], now=NOW+timedelta(hours=2))
        self.assertEqual(result['status'], 'ok')
        self.assertEqual(self.acquired, [original['url']])
        self.assertEqual(len(self.github.uploads), 1)
        artifact = result['artifacts'][0]
        self.assertEqual(artifact['family'], 'unknown')
        self.assertEqual(artifact['source_urls'], [original['url']])
        self.assertEqual(artifact['metadata_assertions'][0]['url'], historical_url)
        self.assertEqual(artifact['metadata_assertions'][0]['expected_sha256'], digest)
        self.assertEqual(result['source_observations']['owner/repo'][old['acquisition_id']]['status'],
                         'reconciled')
        self.assertEqual(result['gaps'], [])
        again = self.run_archive([old], now=NOW+timedelta(days=8))
        self.assertEqual(len(again['artifacts'][0]['metadata_assertions']), 1)
        self.assertNotIn(historical_url, self.acquired)
        self.assertTrue(all(url == original['url'] for url in self.acquired))

    def test_historical_checksums_wait_for_versioned_bytes_not_current_redirect(self):
        redirect = 'https://www.sonos.com/en/redir/controller_software_mac2'
        bodies = [b'old installer 15.2', b'old installer 15.3']
        current = {**self.candidate('controller.dmg', current=True, platform='macos'),
                   'url': redirect}
        old = [{**current, 'current': False, 'version': version,
                'acquisition_id': 'metadata:' + version,
                'expected_sha256': hashlib.sha256(body).hexdigest(),
                'sources': ['homebrew-history:' + version]}
               for version, body in zip(('15.2', '15.3'), bodies, strict=True)]
        self.data[redirect] = b'current installer'
        stale = {'candidate': old[0], 'status': 'failed', 'error': 'checksum mismatch',
                 'checked_at': NOW.isoformat(), 'next_attempt_at': (NOW+timedelta(days=7)).isoformat()}
        self.receipt.write_text(json.dumps({'artifacts': [], 'gaps': [old[0]],
            'source_observations': {'owner/repo': {old[0]['acquisition_id']: stale}}}))
        first = self.run_archive([current, *old])
        self.assertEqual(self.acquired, [redirect])
        self.assertEqual(first['artifact_total'], 1)
        self.assertEqual(first['gap_total'], 2)
        self.assertEqual(first['errors'], [])
        self.assertEqual(first['status'], 'partial')
        observations = first['source_observations']['owner/repo']
        self.assertEqual({observations[c['acquisition_id']]['status'] for c in old},
                         {'awaiting-source'})

        versioned = self.candidate('Sonos_15.2.dmg', platform='macos', version='15.2')
        self.data[versioned['url']] = bodies[0]
        self.run_archive([versioned], now=NOW+timedelta(hours=1))
        final = self.run_archive([], now=NOW+timedelta(hours=2))
        self.assertEqual(self.acquired, [redirect, versioned['url']])
        self.assertEqual(final['errors'], [])
        self.assertEqual([row['acquisition_id'] for row in final['gaps']], ['metadata:15.3'])
        seen = final['source_observations']['owner/repo']
        self.assertEqual(seen['metadata:15.2']['status'], 'reconciled')

    def test_missing_published_binary_does_not_reconcile_historical_checksum(self):
        original = self.candidate()
        first = self.run_archive([original])
        digest = first['artifacts'][0]['sha256']
        self.github.releases[('owner/repo', 'apps-windows')].clear()
        old = self.candidate('historic.exe', expected_sha256=digest,
            acquisition_id='package-metadata:historic',
            sources=['winget-history:historic:manifests/Sonos/old.yaml'])
        result = self.run_archive([old], now=NOW+timedelta(hours=2))
        self.assertEqual(len(self.acquired), 1)
        self.assertEqual(result['status'], 'partial')
        self.assertEqual(result['source_observations']['owner/repo'][old['acquisition_id']]['status'], 'failed')
        self.assertNotIn('metadata_assertions', result['artifacts'][0])

    def test_checksum_mismatch_does_not_claim_verified_publication(self):
        result = self.run_archive([self.candidate(expected_sha256='0' * 64)])
        self.assertEqual(result['artifact_total'], 0)
        self.assertEqual(result['status'], 'partial')
        self.assertEqual(len(self.github.uploads), 0)


class AtomicCheckpointTests(unittest.TestCase):
    def test_failed_replacement_keeps_previous_checkpoint_and_removes_temporary_file(self):
        from sonos_firmware.storage import atomic_json
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            path = root / 'state.json'
            atomic_json(path, {'preserved': True})
            previous = path.read_bytes()
            with patch('sonos_firmware.storage.os.replace', side_effect=OSError('fixture disk error')):
                with self.assertRaises(OSError):
                    atomic_json(path, {'new': 'checkpoint'})
            self.assertEqual(path.read_bytes(), previous)
            self.assertEqual(list(root.iterdir()), [path])


if __name__ == '__main__':
    unittest.main()
