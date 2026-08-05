"""Best-effort footprint introspection per platform.

Where a platform's console/API exposes nothing programmatically
observable, record "not observable" -- honesty over silence.
"""
from __future__ import annotations

import argparse
import json
import time
from pathlib import Path
from typing import Any

import yaml

from .driver_factory import close_driver, get_driver

ROOT = Path(__file__).resolve().parents[1]
CONFIG = ROOT / "config" / "platforms.yaml"
RESULTS = ROOT / "results"


def _count(driver, query: str) -> int:
    with driver.session() as s:
        rec = s.run(query).single()
        return int(rec[0]) if rec else -1


def footprint_platform(cfg: dict[str, Any]) -> dict[str, Any]:
    name = cfg["name"]
    out: dict[str, Any] = {"platform": name, "display_name": cfg.get("display_name", name)}
    driver = get_driver(cfg)
    try:
        for metric, query in {
            "nodes": "MATCH (n:Paper) RETURN count(n)",
            "edges": "MATCH ()-[r:CITES]->() RETURN count(r)",
        }.items():
            try:
                out[metric] = _count(driver, query)
            except Exception as exc:
                out[metric] = f"not observable ({type(exc).__name__})"
        try:
            rec = driver.execute_query(
                "CALL db.labels() YIELD label RETURN label"
            ).records
            out["labels"] = [r[0] for r in rec]
        except Exception:
            out["labels"] = "not observable"
        try:
            rec = driver.execute_query(
                "SHOW INDEXES YIELD name, type, state RETURN name, type, state"
            ).records
            out["indexes"] = [list(r) for r in rec]
        except Exception:
            out["indexes"] = "not observable"
    finally:
        close_driver(driver)
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--platform")
    ap.add_argument("--all", action="store_true")
    args = ap.parse_args()

    with open(CONFIG, encoding="utf-8") as f:
        platforms = yaml.safe_load(f)["platforms"]
    cfgs = [{"name": k, **v} for k, v in platforms.items()]
    if args.platform:
        cfgs = [c for c in cfgs if c["name"] == args.platform]
    if not cfgs:
        raise SystemExit("no platform selected")

    RESULTS.mkdir(exist_ok=True)
    for cfg in cfgs:
        print(f"Footprint: {cfg['name']} ...", flush=True)
        res = footprint_platform(cfg)
        out = RESULTS / f"footprint_{cfg['name']}_{time.strftime('%Y%m%d_%H%M%S')}.json"
        out.write_text(json.dumps(res, indent=2), encoding="utf-8")
        print(f"  {json.dumps(res, indent=2)}", flush=True)


if __name__ == "__main__":
    main()
