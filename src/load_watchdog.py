"""Watchdog for long background loads: re-invokes the serial loader until
the edge count matches data/edges.csv. MERGE is idempotent and the loader
has --resume, so every restart continues safely from the previous state.

Usage: python src/load_watchdog.py --platform cognodb [--every SECONDS]
"""
from __future__ import annotations

import argparse
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EDGES_TOTAL = sum(1 for _ in open(ROOT / "data" / "edges.csv", encoding="utf-8")) - 1


def edge_count(platform: str) -> int:
    import yaml

    with open(ROOT / "config" / "platforms.yaml", encoding="utf-8") as f:
        cfg = {"name": platform, **yaml.safe_load(f)["platforms"][platform]}
    sys.path.insert(0, str(ROOT))
    from src.driver_factory import get_driver, close_driver

    d = get_driver(cfg)
    try:
        with d.session() as s:
            rec = s.run("MATCH ()-[r:CITES]->() RETURN count(r)").single()
            return int(rec[0]) if rec else 0
    finally:
        close_driver(d)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--platform", required=True)
    ap.add_argument("--every", type=int, default=60)
    args = ap.parse_args()

    while True:
        have = edge_count(args.platform)
        print(f"[watchdog] edges {have:,}/{EDGES_TOTAL:,}", flush=True)
        if have >= EDGES_TOTAL:
            print("[watchdog] full load complete", flush=True)
            return 0
        proc = subprocess.run(
            [sys.executable, "-m", "src.loader", "--platform", args.platform, "--resume"],
            cwd=ROOT,
            capture_output=True,
            text=True,
        )
        print(proc.stdout[-500:], flush=True)
        if proc.returncode == 0:
            continue
        print(proc.stderr[-500:], flush=True)
        print(f"[watchdog] loader failed, retrying in {args.every}s", flush=True)
        time.sleep(args.every)


if __name__ == "__main__":
    sys.exit(main())
