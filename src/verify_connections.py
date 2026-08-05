"""Standalone connectivity check for all 5 platforms.
Run: python -m src.verify_connections
"""
from __future__ import annotations

import time
from pathlib import Path

import yaml

from .driver_factory import close_driver, get_driver

ROOT = Path(__file__).resolve().parents[1]
CONFIG = ROOT / "config" / "platforms.yaml"


def check_one(cfg: dict) -> dict:
    result = {"platform": cfg["name"], "display_name": cfg.get("display_name", cfg["name"])}
    t0 = time.perf_counter()
    try:
        driver = get_driver(cfg)
        driver.verify_connectivity()
        result["status"] = "OK"
        result["round_trip_ms"] = round((time.perf_counter() - t0) * 1000, 1)
        close_driver(driver)
    except Exception as exc:
        result["status"] = "FAILED"
        result["error"] = f"{type(exc).__name__}: {exc}"
        result["round_trip_ms"] = round((time.perf_counter() - t0) * 1000, 1)
    return result


def main() -> None:
    with open(CONFIG, encoding="utf-8") as f:
        platforms = yaml.safe_load(f)["platforms"]

    print(f"{'Platform':<20} {'Status':<8} {'RTT (ms)':<10} Error")
    print("-" * 80)
    results = []
    for name, cfg in platforms.items():
        r = check_one({"name": name, **cfg})
        results.append(r)
        err = r.get("error", "")
        print(f"{r['platform']:<20} {r['status']:<8} {r['round_trip_ms']:<10} {err}")

    ok = sum(1 for r in results if r["status"] == "OK")
    print("-" * 80)
    print(f"{ok}/{len(results)} platforms connected")


if __name__ == "__main__":
    main()
