"""Regression coverage for the resumable public discovery checkpoint."""
import json
from pathlib import Path
import tempfile
import unittest

from sonos_firmware.frontier import _distribution_scope
from sonos_firmware.frontier_checkpoint import read_frontier, write_frontier


class FrontierCheckpointTests(unittest.TestCase):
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
