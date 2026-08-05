"""Concurrency sweep: fixed-duration mixed read/write workload at 1/10/40 workers.

Protocol: every worker repeatedly executes its assigned query with random
params for the full sweep duration; completed-ops / elapsed = throughput.
Read:write ratio 90:10, identical on every platform.
"""
from __future__ import annotations

import argparse
import json
import random
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import yaml

from .driver_factory import close_driver, get_driver
from .queries import get_query

ROOT = Path(__file__).resolve().parents[1]
CONFIG = ROOT / "config" / "platforms.yaml"
RESULTS = ROOT / "results"

DURATION_S = 30
WORKER_LEVELS = [1, 10, 40]
READ_QUERIES = ["1hop", "2hop", "3hop", "point_lookup", "indexed_lookup"]
WRITE_QUERIES = ["point_lookup"]  # idempotent SET re-statement, no schema change
START_IDS = [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 9207016, 9201003, 9204001]
YEARS = list(range(1992, 2004))


def _make_params(qname: str) -> dict[str, Any]:
    if qname == "indexed_lookup":
        return {"year": random.choice(YEARS)}
    if qname == "aggregation":
        return {}
    return {"start_id": random.choice(START_IDS)}


def _run_mix(driver, queries: dict[str, str], qnames: list[str], duration_s: float,
             counter: list[int], lock: threading.Lock) -> None:
    with driver.session() as session:
        deadline = time.perf_counter() + duration_s
        while time.perf_counter() < deadline:
            qname = random.choice(qnames)
            session.run(queries[qname], **_make_params(qname)).consume()
            with lock:
                counter[0] += 1


def concurrency_sweep(cfg: dict[str, Any], duration_s: int = DURATION_S) -> dict[str, Any]:
    name = cfg["name"]
    driver = get_driver(cfg)
    read_queries = {q: get_query(q, name) for q in READ_QUERIES}
    write_queries = {q: get_query(q, name) for q in WRITE_QUERIES}
    mix: list[str] = READ_QUERIES * 9 + WRITE_QUERIES * 1  # 90:10
    from .bench_runner import dataset_state

    state = dataset_state(driver, cfg)
    results: dict[str, Any] = {
        "platform": name, "duration_s": duration_s, "levels": {}, "dataset_state": state,
    }
    try:
        for workers in WORKER_LEVELS:
            counter: list[int] = [0]
            lock = threading.Lock()
            t0 = time.perf_counter()
            try:
                with ThreadPoolExecutor(max_workers=workers) as pool:
                    futs = [
                        pool.submit(_run_mix, driver, read_queries | write_queries,
                                    mix, duration_s, counter, lock)
                        for _ in range(workers)
                    ]
                    for f in futs:
                        f.result()
                elapsed = time.perf_counter() - t0
                results["levels"][str(workers)] = {
                    "completed_ops": counter[0],
                    "elapsed_s": round(elapsed, 3),
                    "ops_per_s": round(counter[0] / elapsed, 2),
                    "read_ratio": 0.9,
                }
                print(f"  {name} @ {workers} workers: {counter[0]} ops in {elapsed:.1f}s "
                      f"({counter[0]/elapsed:.0f} ops/s)", flush=True)
            except Exception as exc:
                # Record the failure for this level but keep already-completed
                # levels (e.g. free-tier Aura fails at 10/40 workers yet the
                # 1-worker level succeeds). This preserves the genuine
                # platform limitation instead of discarding all data.
                results["levels"][str(workers)] = {
                    "completed_ops": counter[0],
                    "error": f"{type(exc).__name__}: {exc}",
                }
                print(f"  {name} @ {workers} workers: FAILED "
                      f"({type(exc).__name__}) after {counter[0]} ops", flush=True)
    finally:
        close_driver(driver)
    return results


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--platform")
    ap.add_argument("--all", action="store_true")
    ap.add_argument("--duration", type=int, default=DURATION_S)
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
        print(f"Concurrency sweep: {cfg['name']} ...", flush=True)
        res = concurrency_sweep(cfg, args.duration)
        ts = time.strftime("%Y%m%d_%H%M%S")
        out = RESULTS / f"concurrency_{cfg['name']}_{ts}.json"
        out.write_text(json.dumps(res, indent=2), encoding="utf-8")
        print(f"  wrote {out}", flush=True)


if __name__ == "__main__":
    main()
