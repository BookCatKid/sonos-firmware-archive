"""Store outages are pending observations, never CI failures or false snapshots."""
import importlib.util
import json
import tempfile
import unittest
import urllib.error
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]


def load(name):
    path = ROOT / "scripts/apps" / (name + ".py")
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class StoreListingRetryTests(unittest.TestCase):
    def test_apple_unavailable_source_is_partial_and_does_not_replace_snapshot(self):
        apple = load("check_new_apple_apps")
        from sonos_firmware.platform.tasks import store_apple
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            report, current = root / "report.json", root / "current.json"
            with patch("sys.argv", ["apple", "--output", str(report),
                                    "--discovery-output", str(current)]), \
                 patch.object(apple, "fetch", side_effect=urllib.error.URLError("store offline")):
                self.assertEqual(apple.main(), 0)
            self.assertEqual(json.loads(report.read_text())["status"], "partial")
            self.assertFalse(current.exists())
            store_apple(root, current)
            self.assertFalse((root / "data/apps/apple-app-store.json").exists())

    def test_apple_implementation_bug_is_not_disguised_as_store_outage(self):
        apple = load("check_new_apple_apps")
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            with patch("sys.argv", ["apple", "--output", str(root / "report.json"),
                                    "--discovery-output", str(root / "current.json")]), \
                 patch.object(apple, "fetch", side_effect=TypeError("broken parser")):
                with self.assertRaisesRegex(TypeError, "broken parser"):
                    apple.main()

    def test_google_play_missing_date_or_http_outage_is_partial(self):
        store = load("discover_google_play_listings")
        with tempfile.TemporaryDirectory() as temporary:
            output = Path(temporary) / "current.json"
            def fetch(package, family):
                if package.endswith("acr2"):
                    return {"package": package, "family": family, "updated_on": None}
                raise urllib.error.URLError("temporarily unavailable")
            with patch("sys.argv", ["discover", "--output", str(output)]), \
                 patch.object(store, "fetch", side_effect=fetch):
                self.assertEqual(store.main(), 0)
            data = json.loads(output.read_text())
            self.assertEqual(data["status"], "partial")
            self.assertEqual(len(data["source_errors"]), 2)

    def test_google_play_checker_does_not_promote_partial_discovery(self):
        monitor = load("check_new_google_play_apps")
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            current, report = root / "current.json", root / "report.json"
            def discover(*args, **kwargs):
                current.write_text(json.dumps({"status": "partial", "listings": [],
                                               "source_errors": [{"error": "HTTP 429"}]}))
            with patch("sys.argv", ["check", "--output", str(report),
                                    "--discovery-output", str(current)]), \
                 patch.object(monitor.subprocess, "run", side_effect=discover):
                self.assertEqual(monitor.main(), 0)
            self.assertEqual(json.loads(report.read_text())["status"], "partial")
            from sonos_firmware.platform import tasks
            tasks.ROOT  # Tasks read only the supplied root.
            with patch("sys.argv", ["tasks", "--root", str(root), "store-google-play-metadata",
                                    "--current", str(current)]), \
                 patch.dict("os.environ", {"GITHUB_ACTIONS": "true"}):
                tasks.main()
            self.assertFalse((root / "data/apps/google-play-listings.json").exists())


if __name__ == "__main__":
    unittest.main()
