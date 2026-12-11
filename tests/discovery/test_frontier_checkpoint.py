"""Regression coverage for the resumable public discovery checkpoint."""
import json
from pathlib import Path
import tempfile
import unittest

from sonos_firmware.frontier import _distribution_scope
from sonos_firmware.frontier_checkpoint import pack_frontier, read_frontier, write_frontier


class FrontierCheckpointTests(unittest.TestCase):
    def test_redirect_observations_share_content_without_losing_witnesses(self):
        url = 'https://update.sonos.com/firmware/current/update.upm'
        metadata = {'model': 8, 'version': '1.0-12345', 'default': {'firmware': url}}
        aliases = [f'https://update.sonos.com/firmware/historical-{n}/update.upm'
                   for n in range(1_000)]
        observations = [{'url': url, 'request_url': alias, 'advertised_by': alias,
                         'snapshot': f'capture-{n}', 'metadata': metadata}
                        for n, alias in enumerate(aliases)]
        state = {'roots': aliases, 'graph': {
            'manifests': observations,
            'documents': [{'url': aliases[0], 'metadata': {'version': '2.0-23456'}}],
            'failures': [{'url': aliases[1], 'status': 503, 'error': 'retry later'},
                         {'url': aliases[2], 'status': 404, 'advertised_by': None}],
        }}
        legacy = {**state, 'url_table': aliases, 'roots': list(range(len(aliases)))}
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / 'frontier.json'
            path.write_text(json.dumps(legacy, separators=(',', ':')))
            previous_size = path.stat().st_size
            self.assertEqual(read_frontier(path), state)
            write_frontier(path, state)
            packed = json.loads(path.read_text())
            self.assertEqual(len(packed['url_table']), len(aliases) + 1)
            self.assertEqual(len(packed['graph']['observation_metadata']), 2)
            self.assertLess(path.stat().st_size, previous_size * 0.65)
            restored = read_frontier(path)
            self.assertEqual(restored, state)
            self.assertEqual(pack_frontier(restored), packed)
            restored['graph']['manifests'][0]['metadata']['default'].clear()
            self.assertEqual(restored['graph']['manifests'][1]['metadata'], metadata)

    def test_repeated_links_do_not_enlarge_checkpoint_or_lose_provenance(self):
        root = 'https://update.sonos.com/firmware/example/update.upm'
        other = 'https://update.sonos.com/firmware/other/update.upm'
        target = 'https://update.sonos.com/firmware/example/package.upd'
        edge = {'url': target, 'parent': root, 'reason': 'image'}
        different_parent = {**edge, 'parent': other}
        different_reason = {**edge, 'reason': 'default-base'}
        directory = {'version': '1.0-12345', 'directory': root.rsplit('/', 1)[0]}
        state = {
            'roots': [root, other, root],
            'pending_manifest_urls': [other],
            'graph': {
                'edges': [edge] * 20_000 + [different_parent, different_reason],
                'directories': [directory] * 20_000,
                'pending_manifest_urls': [other],
                'failures': [{'url': other, 'status': 503}],
            },
        }
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / 'firmware-frontier.json'
            path.write_text(json.dumps(state))
            self.assertGreater(path.stat().st_size, 100_000)
            self.assertEqual(read_frontier(path), state)
            expected_scope = _distribution_scope(state, Path(temporary))
            write_frontier(path, state)
            self.assertLess(path.stat().st_size, 850)
            restored = read_frontier(path)
            self.assertEqual(restored['roots'], [root, other])
            self.assertEqual(restored['pending_manifest_urls'], [other])
            self.assertEqual(restored['graph'], {
                **state['graph'], 'edges': [edge, different_parent, different_reason],
                'directories': [directory],
            })
            self.assertEqual(_distribution_scope(restored, Path(temporary)), expected_scope)
            self.assertIn(target, expected_scope)
            self.assertEqual(len(state['graph']['edges']), 20_002)
            saved = path.read_bytes()
            write_frontier(path, restored)
            self.assertEqual(path.read_bytes(), saved)
