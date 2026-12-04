"""Errors and incomplete APKPure listings must not become version selectors."""
import importlib.util
import json
import subprocess
import unittest
from pathlib import Path
from unittest.mock import patch

SPEC = importlib.util.spec_from_file_location('apk_version_discovery',
    Path(__file__).resolve().parents[2]/'scripts/apps/sweep_android_store_history.py')
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)
PACKAGE = 'com.sonos.acr2'


class AndroidVersionDiscoveryTests(unittest.TestCase):

    def test_apkeep_listing_uses_supported_runner_arguments(self):
        body = json.dumps({'source': 'APKPure', 'apps': {PACKAGE: {
            'available_versions': [{'version': '1.2.3'}, {'version': '1.2.3'},
                                   {'version': '1.2.4'}]}}})
        def run(command):
            self.assertEqual(command[:6], ['apkeep', '-a', PACKAGE, '-d',
                                           'apk-pure', '-o'])
            self.assertEqual(command[-2], '--list-versions')
            return subprocess.CompletedProcess(command, 0, body)
        with patch.object(MODULE, 'run_apkeep', side_effect=run) as mocked:
            self.assertEqual(MODULE.discover_versions('apkeep', PACKAGE), ['1.2.3', '1.2.4'])
        mocked.assert_called_once()

    def test_unexpected_programming_error_is_not_recorded_as_store_outage(self):
        import sys
        import tempfile
        with tempfile.TemporaryDirectory() as temporary:
            ledger = Path(temporary)/'history.json'
            with patch.object(sys, 'argv', ['sweep', '--package', PACKAGE,
                                              '--ledger', str(ledger),
                                              '--receipt', str(Path(temporary)/'receipt.json')]), \
                 patch.object(MODULE, 'discover_sdk_levels', return_value={'levels': [29], 'errors': []}), \
                 patch.object(MODULE, 'discover_apkpure', return_value={'variants': [], 'errors': []}), \
                 patch.object(MODULE, 'discover_versions', side_effect=TypeError('coding bug')):
                with self.assertRaisesRegex(TypeError, 'coding bug'):
                    MODULE.main()

    def test_tool_errors_empty_or_malformed_lists_are_discovery_failures(self):
        payloads = [
            '| Invalid app response for com.sonos.acr2. Skipping...',
            json.dumps({'source': 'APKPure', 'apps': {PACKAGE: {'error': 'Invalid app response.'}}}),
            json.dumps({'source': 'APKPure', 'apps': {PACKAGE: {'available_versions': []}}}),
            json.dumps({'source': 'APKPure', 'apps': {PACKAGE: {'available_versions': [{'version': 'bad selector'}]}}}),
            json.dumps({'source': 'APKPure', 'apps': {PACKAGE: {'available_versions': [None]}}}),
            json.dumps({'source': 'other', 'apps': {PACKAGE: {'available_versions': [{'version': '1.0'}]}}}),
        ]
        for body in payloads:
            with self.subTest(body=body), patch.object(MODULE, 'run_apkeep',
                    return_value=subprocess.CompletedProcess(['apkeep'], 0, body)):
                with self.assertRaisesRegex(RuntimeError, 'could not validate APKPure'):
                    MODULE.discover_versions('apkeep', PACKAGE)
