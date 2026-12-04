#!/usr/bin/env python3
"""Detect changes to official Sonos Google Play listing update dates."""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--baseline", type=Path,
                        default=ROOT / "data/apps/google-play-listings.json")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--discovery-output", type=Path, required=True)
    args = parser.parse_args()
    subprocess.run([
        sys.executable, str(ROOT / "scripts/apps/discover_google_play_listings.py"),
        "--output", str(args.discovery_output),
    ], cwd=ROOT, check=True)
    current = json.loads(args.discovery_output.read_text())
    if current.get('status') == 'partial':
        report = {
            "schema_version": 1,
            "checked": datetime.now(timezone.utc).isoformat(),
            "status": "partial",
            "source_errors": current.get('source_errors', []),
        }
    else:
        baseline = json.loads(args.baseline.read_text()) if args.baseline.exists() else {'listings': []}
        known = {x["package"]: x.get("updated_on") for x in baseline["listings"]}
        changed = [x for x in current["listings"] if known.get(x["package"]) != x.get("updated_on")]
        report = {
            "schema_version": 1,
            "checked": datetime.now(timezone.utc).isoformat(),
            "status": "change-detected" if changed else "ok",
            "changed_total": len(changed),
            "changed_listings": changed,
            "baseline_updated_on": known,
        }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2) + "\n")
    print(f"Google Play listings: status={report['status']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
