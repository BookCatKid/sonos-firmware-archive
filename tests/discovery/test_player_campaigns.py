import tempfile
import unittest
import urllib.error
from pathlib import Path

from sonos_firmware.crawl import crawl_manifests
from sonos_firmware.player_campaigns import player_campaign_leads
from tests.discovery.test_frontier import scan_frontier

HOST = 'https://update-firmware.sonos.com'
# Independently generated known SHA-256 prefix fixtures, not a real Sonos campaign.
PLAYER = HOST + '/firmware/products/players/cep90/prod/83.4-12345-4C86D9BF6861C135-RC-2/83.4-12345-1-8.upd'
LEGACY = HOST + '/firmware/Prod/83.5-78900-v21.3-tokn-SP-1/83.5-78900-1-8.upd'
DERIVED = HOST + '/firmware/products/players/cep90/prod/83.5-78900-DE89EBFBFD15B2D6-SP-1/83.5-78900-1-8.upd'


def candidate(url, source='image'):
    version, _, model = url.rsplit('/', 1)[1].removesuffix('.upd').rsplit('-', 2)
    return {'url':url, 'version':version, 'source':source, 'package_model':int(model),
            'filename':url.rsplit('/',1)[1]}


def missing(url):
    raise urllib.error.HTTPError(url, 404, 'missing', {}, None)


class PlayerCampaignTests(unittest.TestCase):
    def test_discovers_only_observed_legacy_build_label_and_witnessed_platform_model(self):
        rows = [candidate(PLAYER), candidate(LEGACY), candidate(LEGACY.replace('-1-8.upd','-1-9.upd')),
                candidate(LEGACY.replace('83.5-78900','84.5-78900')),
                candidate(LEGACY.replace('/Prod/','/Dev/'))]
        result = player_campaign_leads(rows, {})
        self.assertEqual(list(result), [DERIVED])
        self.assertEqual(result[DERIVED]['parent_url'], LEGACY)
        self.assertEqual(result[DERIVED]['campaign_witness'], PLAYER)

    def test_bogus_hash_or_unprobed_default_does_not_teach_a_platform(self):
        self.assertFalse(player_campaign_leads([candidate(LEGACY), candidate(PLAYER.replace('4C86D','9F000'))], {}))
        rows = [candidate(LEGACY), candidate(PLAYER, 'default-base')]
        self.assertFalse(player_campaign_leads(rows, {}))
        self.assertIn(DERIVED, player_campaign_leads(rows, {PLAYER:{'available':True}}))
        self.assertFalse(player_campaign_leads([candidate(LEGACY), candidate(PLAYER,'derived-player-campaign')],
                                              {PLAYER:{'available':True}}))

    def test_frontier_records_live_probe_and_reuses_negative_cooldown(self):
        seen = []
        def probe(row):
            seen.append(row.url)
            return {'available': row.url == PLAYER, 'http_status': 200 if row.url == PLAYER else 404}
        inputs = {'candidates':[candidate(PLAYER),candidate(LEGACY)]}
        with tempfile.TemporaryDirectory() as d:
            first = scan_frontier(inputs, Path(d), work_units=10, probe_fn=probe, metadata_fetch=lambda: (b'', {}))
            self.assertIn(DERIVED, seen)
            self.assertFalse(first['probes'][DERIVED]['available'])
            self.assertEqual(first['probes'][DERIVED]['campaign_witness'],PLAYER)
            seen.clear()
            scan_frontier(first, Path(d), work_units=10, probe_fn=probe, metadata_fetch=lambda: (b'', {}))
        self.assertNotIn(DERIVED, seen)

    def test_prod_manifest_with_dev_payload_supplies_one_way_production_lead(self):
        root = LEGACY.rsplit('/',1)[0]+'/update.upm'
        dev = LEGACY.replace('/Prod/','/Dev/')
        xml = f'<update_manifest version="1.1"><image model="8" version="83.5-78900">{dev}</image></update_manifest>'.encode()
        with tempfile.TemporaryDirectory() as d:
            graph = crawl_manifests({},[{'url':root,'body':xml}],[],Path(d),delay=0,fetch=missing)
        candidates={c.url:c for c in graph['candidates']}
        self.assertIn(dev,candidates)
        self.assertEqual(candidates[LEGACY].source, 'manifest-production-counterpart')
        self.assertEqual(candidates[LEGACY].advertised_by,root)

    def test_legacy_manifest_path_may_return_other_versions_without_relabeling_payload(self):
        root = LEGACY.rsplit('/',1)[0]+'/update.upm'
        xml=(f'<update_manifest version="1.1" system_version="83.4-12345">'
             f'<image model="8" version="83.4-12345">{PLAYER}</image></update_manifest>').encode()
        with tempfile.TemporaryDirectory() as d:
            result=crawl_manifests({},[{'url':root,'body':xml}],[],Path(d),delay=0,fetch=missing)
        self.assertEqual(result['manifests'][0]['request_url'], root)
        self.assertEqual(result['manifests'][0]['metadata']['system_version'], '83.4-12345')
        self.assertEqual([(c.url,c.version) for c in result['candidates']], [(PLAYER,'83.4-12345')])
