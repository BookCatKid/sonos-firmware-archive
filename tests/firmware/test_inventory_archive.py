import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from sonos_firmware import inventory_archive as inventory
from sonos_firmware.catalog import validate_catalog
from sonos_firmware.firmware_archive import register_capture
from sonos_firmware.storage import atomic_json
from tests.firmware.test_firmware_archive import captured, candidate
from tests.firmware.test_upd import section


def run_inventory(root, work, repository, keys, *, work_units=None, **kwargs):
    checks = 0
    def wind_down():
        nonlocal checks
        checks += 1
        return work_units is not None and checks > work_units
    with patch.object(inventory, 'winding_down', side_effect=wind_down):
        return inventory.inventory_preserved(root, work, repository, keys, **kwargs)


class InventoryArchiveTests(unittest.TestCase):
    def test_inventories_continue_in_source_order_across_wind_downs(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            bodies = {}
            first, body = self.source(root, 'a')
            bodies[first['id']] = body
            waiting, body = self.source(root, 'z')
            bodies[waiting['id']] = body
            calls = []
            def acquire(package, path, repo):
                calls.append(package['id'])
                path.write_bytes(bodies[package['id']])
            with patch.object(inventory, 'publish_verified', return_value={'url': 'https://github.com/fixture/asset'}):
                run_inventory(root, root/'worker', 'owner/repo', root/'keys',
                                             acquire=acquire, work_units=1)
                newcomer, body = self.source(root, 'a0')
                bodies[newcomer['id']] = body
                run_inventory(root, root/'worker', 'owner/repo', root/'keys',
                                             acquire=acquire, work_units=1)
            self.assertEqual(calls, [first['id'], waiting['id']])


    def source(self, root, name='one', body=None):
        body = body or section(99, 0, name.encode())
        row = candidate(name, filename=name+'.upd', package_model=8)
        package = register_capture(root, captured(row, body))
        return package, body

    def test_inventory_is_published_for_any_model_and_does_not_duplicate_ciphertext(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            package, body = self.source(root)
            uploads = []
            def publish(repo, tag, path, size, digest):
                self.assertEqual(path.stat().st_size, size)
                self.assertEqual(hashlib.sha256(path.read_bytes()).hexdigest(), digest)
                uploads.append(path.name)
                return {'url': 'https://github.com/fixture/asset'}
            with patch.object(inventory, 'publish_verified', side_effect=publish):
                result = run_inventory(root, root/'worker', 'owner/repo', root/'keys',
                    acquire=lambda package, path, repo: path.write_bytes(body))
            self.assertEqual(result['published'], 1)
            self.assertEqual(len(uploads), 2)
            record = json.loads((root/'data/catalog.json').read_text())['packages'][0]['inventory']
            self.assertTrue(record['complete'])
            self.assertEqual(record['source_sha256'], package['sha256'])
            self.assertEqual(validate_catalog(root), [])
            self.assertEqual(list((root/'worker').iterdir()), [])
            with patch.object(inventory, 'publish_verified') as publish:
                again = run_inventory(root, root/'worker', 'owner/repo', root/'keys', acquire=lambda *a: self.fail('source reacquired'))
            self.assertEqual(again['attempted'], 0)
            publish.assert_not_called()

    def test_bad_source_does_not_block_another(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            first, _ = self.source(root, 'one')
            second, body = self.source(root, 'two')
            def acquire(package, path, repo):
                path.write_bytes(b'wrong' if package['id'] == first['id'] else body)
            with patch.object(inventory, 'publish_verified', return_value={'url': 'https://github.com/fixture/asset'}):
                result = run_inventory(root, root/'worker', 'owner/repo', root/'keys', acquire=acquire, work_units=2)
            self.assertEqual(result['attempted'], 2)
            self.assertEqual(result['published'], 1)
            rows = {row['id']: row for row in json.loads((root/'data/catalog.json').read_text())['packages']}
            self.assertNotIn('inventory', rows[first['id']])
            self.assertIn('inventory', rows[second['id']])

    def test_unavailable_github_source_preserves_independent_inventory_work(self):
        from sonos_firmware.releases import ReleaseDownloadUnavailable
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            first, _ = self.source(root, 'one')
            second, body = self.source(root, 'two')
            def acquire(package, path, repo):
                if package['id'] == first['id']:
                    raise ReleaseDownloadUnavailable('GitHub Release download unavailable')
                path.write_bytes(body)
            with patch.object(inventory, 'publish_verified', return_value={'url': 'https://github.com/fixture/asset'}):
                result = run_inventory(root, root/'worker', 'owner/repo', root/'keys',
                                       acquire=acquire, work_units=2)
            self.assertEqual(result['published'], 1)
            self.assertTrue(result['pending'])
            self.assertEqual(result['errors'], [{'package_id': first['id'],
                                                  'error': 'GitHub Release download unavailable',
                                                  'kind': 'source-unavailable'}])
            catalog = json.loads((root/'data/catalog.json').read_text())['packages']
            self.assertTrue(any(row['id'] == second['id'] and row.get('inventory') for row in catalog))

    def test_lost_upload_response_recovers_without_source_or_keys(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            package, body = self.source(root)
            remote = {}
            def publish(repo, tag, path, size, digest):
                remote[path.name] = {'url': 'https://github.com/fixture/'+path.name, 'size': size, 'digest': digest}
                if path.name.endswith('.tar.xz'):
                    raise TimeoutError('lost response')
                return remote[path.name]
            with patch.object(inventory, 'publish_verified', side_effect=publish):
                first = run_inventory(root, root/'worker', 'owner/repo', root/'keys',
                    acquire=lambda package, path, repo: path.write_bytes(body))
            self.assertEqual(first['published'], 0)
            self.assertNotIn('inventory', json.loads((root/'data/catalog.json').read_text())['packages'][0])
            with patch.object(inventory, 'verified_asset', side_effect=lambda repo, tag, name, size, digest: remote.get(name)):
                result = run_inventory(root, root/'worker', 'owner/repo', root/'keys',
                    acquire=lambda *args: self.fail('source required for publication recovery'))
            self.assertEqual(result['published'], 1)
            self.assertEqual(result['pending'], 0)
            self.assertEqual(validate_catalog(root), [])

    def test_compatible_decoder_keeps_intact_inventories_but_retries_failures(self):
        from sonos_firmware.firmware_inventory import inventory_package
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            good, good_bytes = self.source(root, 'good')
            bad, bad_bytes = self.source(root, 'bad')
            bodies = {good['id']: good_bytes, bad['id']: bad_bytes}
            def acquire(package, destination, repository):
                destination.write_bytes(bodies[package['id']])
            def build(source, directory, keys):
                result = inventory_package(source, directory, keys)
                if source.stem == bad['id']:
                    result['complete'] = False
                    result['errors'] = [{'section_index': 0, 'type': 'FixtureFailure',
                                         'message': 'missing device metadata'}]
                return result
            with patch.object(inventory, 'publish_verified', return_value={'url': 'https://github.com/fixture/asset'}), \
                 patch.object(inventory, 'decoder_revision', return_value='first'):
                result = run_inventory(root, root/'work', 'owner/repo', root/'keys',
                                       acquire=acquire, build=build)
            self.assertEqual(result['published'], 2)
            self.assertEqual(len(result['errors']), 1)
            state_path = root/'data/discovery/firmware-inventories.json'
            state = json.loads(state_path.read_text())
            journal = state['repositories']['owner/repo']
            journal['compatible_decoder_revisions'] = {'second': ['first']}
            atomic_json(state_path, state)
            attempted = []
            def acquire_retry(package, destination, repository):
                attempted.append(package['id'])
                acquire(package, destination, repository)
            with patch.object(inventory, 'publish_verified', return_value={'url': 'https://github.com/fixture/asset'}), \
                 patch.object(inventory, 'decoder_revision', return_value='second'):
                result = run_inventory(root, root/'work', 'owner/repo', root/'keys',
                                       acquire=acquire_retry)
            self.assertEqual(attempted, [bad['id']])
            self.assertEqual(result['published'], 1)
            self.assertEqual(result['errors'], [])
            updated = json.loads(state_path.read_text())['repositories']['owner/repo']['packages']
            self.assertEqual(updated[good['id']]['revision']['decoder_revision'], 'first')
            self.assertEqual(updated[bad['id']]['revision']['decoder_revision'], 'second')

    def test_changed_decoder_or_new_key_makes_a_new_inventory_eligible(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            package, body = self.source(root)
            calls=[]
            def acquire(package, path, repo):
                calls.append(package['id'])
                path.write_bytes(body)
            with patch.object(inventory, 'publish_verified', return_value={'url': 'https://github.com/fixture/asset'}), \
                 patch.object(inventory, 'decoder_revision', return_value='first'):
                run_inventory(root, root/'worker', 'owner/repo', root/'keys', acquire=acquire)
            with patch.object(inventory, 'publish_verified', return_value={'url': 'https://github.com/fixture/asset'}), \
                 patch.object(inventory, 'decoder_revision', return_value='second'):
                result=run_inventory(root, root/'worker', 'owner/repo', root/'keys', acquire=acquire)
            self.assertEqual(result['published'], 1)
            self.assertEqual(len(calls),2)


    def test_catalog_rejects_inventory_bound_to_another_source(self):
        with tempfile.TemporaryDirectory() as temporary:
            root=Path(temporary)
            self.source(root)
            path=root/'data/catalog.json'
            catalog=json.loads(path.read_text())
            catalog['packages'][0]['inventory']={'source_sha256':'0'*64,'complete':True,'publications':{}}
            atomic_json(path,catalog)
            errors=validate_catalog(root)
            self.assertTrue(any('another' in error for error in errors))
            self.assertTrue(any('bundle' in error for error in errors))


    def test_losing_a_key_cannot_replace_an_already_complete_public_inventory(self):
        from cryptography.hazmat.primitives.asymmetric import rsa
        from sonos_firmware.extract import key_recipient_id
        from sonos_firmware.mdp import write_private_key_exclusive
        from tests.recovery.test_key_recovery import envelope
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
            package, body = self.source(root, body=section(99, 4, envelope(b'decoded metadata', key)))
            directory = root/'keys'
            directory.mkdir()
            path = directory/('recipient-'+key_recipient_id(key)+'.pem')
            write_private_key_exclusive(path, key)
            with patch.object(inventory, 'publish_verified', return_value={'url': 'https://github.com/fixture/asset'}):
                run_inventory(root, root/'worker', 'owner/repo', directory,
                    acquire=lambda package, destination, repo: destination.write_bytes(body))
                path.unlink()
                run_inventory(root, root/'worker', 'owner/repo', directory,
                    acquire=lambda package, destination, repo: destination.write_bytes(body))
            receipt = json.loads((root/'data/catalog.json').read_text())['packages'][0]['inventory']
            self.assertTrue(receipt['complete'])
            self.assertEqual(receipt['revision']['ready_recipients'], [key_recipient_id(key)])
