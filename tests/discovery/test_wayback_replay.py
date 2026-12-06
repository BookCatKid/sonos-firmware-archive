"""Exact Wayback replay completeness: retain original crawler-length evidence."""
import io
import unittest
from unittest.mock import patch

from sonos_firmware import archive_replay, installers

SOURCE = 'https://update-software.sonos.com/software/android/acr/SonosAndroidController1305.apk'
STAMP = '20210422173744'
CAPTURE = {'timestamp': STAMP, 'original_url': SOURCE}


class Response(io.BytesIO):
    status = 200

    def __init__(self, *, stored, crawler=None, encoded=False):
        super().__init__(bytes((0x50, 0x4b, 0x03, 0x04)) + b' fixture payload')
        self.headers = {
            'Content-Type': 'application/vnd.android.package-archive',
            'Content-Length': str(stored),
            'X-Archive-Orig-Content-Length': str(stored),
            'Memento-Datetime': 'Thu, 22 Apr 2021 17:37:44 GMT',
        }
        if crawler is not None:
            self.headers['X-Archive-Orig-X-Crawler-Content-Length'] = str(crawler)
        if encoded:
            self.headers['X-Archive-Orig-Content-Encoding'] = 'gzip'

    def geturl(self):
        return archive_replay.replay_url(SOURCE, CAPTURE, allowed=installers.official_source)


class WaybackReplayTests(unittest.TestCase):
    def open(self, response):
        with patch.object(archive_replay.urllib.request, 'build_opener') as builder:
            builder.return_value.open.return_value = response
            return archive_replay.open_capture(SOURCE, CAPTURE, allowed=installers.official_source)

    def test_exposed_crawler_length_rejects_truncated_http_200_without_reading(self):
        response = Response(stored=1048576, crawler=97181982)
        with patch.object(response, 'read', side_effect=AssertionError('must reject before downloading')), \
             self.assertRaisesRegex(ValueError, 'Wayback capture is truncated'):
            self.open(response)
        self.assertTrue(response.closed)

    def test_matching_crawler_length_is_accepted(self):
        response = Response(stored=97181982, crawler=97181982)
        with self.open(response) as stream:
            self.assertEqual(stream.read(4), bytes((0x50, 0x4b, 0x03, 0x04)))

    def test_missing_length_evidence_is_not_treated_as_proof_of_truncation(self):
        response = Response(stored=1048576)
        with self.open(response) as stream:
            self.assertEqual(stream.read(2), b'PK')

    def test_distinct_encoded_lengths_are_not_compared_without_decoding(self):
        response = Response(stored=100, crawler=1000, encoded=True)
        with self.open(response) as stream:
            self.assertEqual(stream.read(2), b'PK')


if __name__ == '__main__':
    unittest.main()
