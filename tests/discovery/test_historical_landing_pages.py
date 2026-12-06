"""Saved and replayed manifests route pages through the same live traversal."""
import json
import tempfile
import unittest
from pathlib import Path

from sonos_firmware import historical_firmware as history
from sonos_firmware.storage import atomic_json

PAGE = 'https://new-downloads.sonos.com/software/start.html'
PAYLOAD = 'https://new-downloads.sonos.com/releases/100.2-345-1-300.upd'
MANIFEST = 'https://update.sonos.com/firmware/history/update.upm'


def candidate(url, filename, model=21):
    return {'url': url, 'filename': filename, 'version': '1.0-1',
            'package_model': model, 'source': 'image'}


class HistoricalLandingPageTests(unittest.TestCase):
    def manifest(self):
        return {'url': MANIFEST, 'sha256': 'a'*64, 'bytes': 100,
                'archive_capture': {'timestamp': '20200101000000'},
                'metadata': {'manifest_links': [], 'landing_links': [PAGE], 'warnings': []},
                'candidates': [candidate(PAGE, 'start.html'), candidate(PAYLOAD, '100.2-345-1-300.upd', 300)]}

    def test_replayed_pages_become_pending_documents_and_keep_payload_leads(self):
        state = {'candidates': [candidate(PAGE, 'start.html')]}
        history.remember_manifest(state, self.manifest())
        self.assertEqual(set(state['pending_manifest_urls']),
                         {PAGE, MANIFEST, PAYLOAD.rsplit('/', 1)[0]+'/update.upm'})
        self.assertEqual([row['url'] for row in state['candidates']], [PAYLOAD])
        self.assertEqual(state['candidates'][0]['historical_manifests'][0]['manifest_url'], MANIFEST)

    def test_android_market_intents_are_recorded_as_store_evidence_not_missing_firmware(self):
        from sonos_firmware.discovery import parse_manifest
        market = 'market://details?id=com.sonos.acr2'
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / 'update.upm'
            path.write_text('<update_manifest version="1.1"><image is_store="1">'
                            +market+'</image></update_manifest>')
            metadata, candidates = parse_manifest(path, source_url=MANIFEST)
            self.assertEqual(candidates, [])
            self.assertEqual(metadata['store_links'], [market])
            self.assertEqual(metadata['landing_links'], [])
            old = self.manifest()
            old['metadata']['landing_links'].append(market)
            state = {}
            history.remember_manifest(state, old)
            self.assertEqual(old['metadata']['store_links'], [market])
            self.assertEqual(old['metadata']['unresolved_links'], [])
            self.assertNotIn(market, state['pending_manifest_urls'])
            self.assertNotIn(market, [row['url'] for row in state['candidates']])
            receipt = Path(temporary) / 'data/discovery/historical-manifest-acquisition.json'
            atomic_json(receipt, {'sources': {'fresh/archive': {'capture': {
                'status': 'preserved', 'url': MANIFEST, 'manifest': old,
                'next_attempt_at': '9999-01-01T00:00:00+00:00'}}}})
            result = history.archive_manifests(Path(temporary), Path(temporary)/'work',
                                               'fresh/archive', {}, paused=True)
            self.assertFalse(result['errors'])
            self.assertEqual(json.loads(receipt.read_text())['sources']['fresh/archive']
                             ['capture']['manifest']['metadata']['store_links'], [market])

    def test_unknown_historical_links_remain_in_saved_metadata_and_errors(self):
        manifest = self.manifest()
        outside = 'https://outside.test/download.html'
        manifest['metadata']['landing_links'].append(outside)
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            path = root/'data/discovery/historical-manifest-acquisition.json'
            atomic_json(path, {'schema_version': 1, 'sources': {'fresh/archive': {'capture': {
                'status': 'preserved', 'url': MANIFEST, 'manifest': manifest,
                'checked_at': '2026-01-01T00:00:00+00:00', 'next_attempt_at': '9999-01-01T00:00:00+00:00'}}}})
            state = {}
            result = history.archive_manifests(root, root/'worker', 'fresh/archive', state, paused=True)
            saved = json.loads(path.read_text())
        self.assertEqual(result['attempted'], 0)
        self.assertEqual(set(state['pending_manifest_urls']),
                         {PAGE, MANIFEST, PAYLOAD.rsplit('/', 1)[0]+'/update.upm'})
        self.assertEqual([row['url'] for row in result['errors']], [outside])
        metadata = saved['sources']['fresh/archive']['capture']['manifest']['metadata']
        self.assertEqual([row['url'] for row in metadata['unresolved_links']], [outside])
