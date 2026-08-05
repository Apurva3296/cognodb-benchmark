"""Warm-up + percentile latency benchmark for the single-client query set."""
from __future__ import annotations

import argparse
import json
import random
import statistics
import time
from pathlib import Path
from typing import Any, Callable

import yaml

from .driver_factory import close_driver, get_driver
from .queries import get_query

ROOT = Path(__file__).resolve().parents[1]
CONFIG = ROOT / "config" / "platforms.yaml"
RESULTS = ROOT / "results"

DEFAULTS = {"iterations": 100, "warmup": 10}
START_IDS = [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 9207016, 9201003, 9204001, 9203006, 9209001]
YEARS = list(range(1992, 2004))


def param_samplers() -> dict[str, Callable[[], dict[str, Any]]]:
    return {
        "1hop": lambda: {"start_id": random.choice(START_IDS)},
        "2hop": lambda: {"start_id": random.choice(START_IDS)},
        "3hop": lambda: {"start_id": random.choice(START_IDS)},
        "point_lookup": lambda: {"start_id": random.choice(START_IDS)},
        "indexed_lookup": lambda: {"year": random.choice(YEARS)},
        "aggregation": lambda: {},
    }


def run_workload(
    driver,
    query: str,
    sampler: Callable[[], dict[str, Any]],
    iterations: int = DEFAULTS["iterations"],
    warmup: int = DEFAULTS["warmup"],
) -> dict[str, float]:
    with driver.session() as session:
        for _ in range(warmup):
            session.run(query, **sampler()).consume()

        latencies: list[float] = []
        for _ in range(iterations):
            params = sampler()
            t0 = time.perf_counter()
            session.run(query, **params).consume()
            latencies.append((time.perf_counter() - t0) * 1000)

    latencies.sort()
    return {
        "p50": statistics.median(latencies),
        "p95": latencies[min(int(len(latencies) * 0.95) - 1, len(latencies) - 1)],
        "p99": latencies[min(int(len(latencies) * 0.99) - 1, len(latencies) - 1)],
        "min": latencies[0],
        "max": latencies[-1],
        "n": len(latencies),
    }


TOTAL_EDGES = sum(1 for _ in open(ROOT / "data" / "edges.csv", encoding="utf-8")) - 1


def dataset_state(driver, cfg: dict[str, Any]) -> dict[str, Any]:
    state: dict[str, Any] = {"total_edges": TOTAL_EDGES}
    try:
        with driver.session() as s:
            rec = s.run("MATCH (n:Paper) RETURN count(n)").single()
            state["nodes"] = int(rec[0])
            rec = s.run("MATCH ()-[r:CITES]->() RETURN count(r)").single()
            state["edges"] = int(rec[0])
    except Exception as exc:
        state["error"] = f"{type(exc).__name__}: {exc}"
        return state
    # Flag BOTH under-count (dropped/partial load) and over-count (duplicated
    # edges from a non-idempotent reload). A platform that reports more edges
    # than the canonical CSV is equally a data-integrity deviation and must be
    # surfaced, not silently accepted.
    state["partial_load"] = state["edges"] != TOTAL_EDGES
    if state["edges"] > TOTAL_EDGES:
        state["edge_overage"] = state["edges"] - TOTAL_EDGES
    return state


def bench_platform(cfg: dict[str, Any], iterations: int, warmup: int) -> dict[str, Any]:
    name = cfg["name"]
    driver = get_driver(cfg)
    results: dict[str, Any] = {
        "platform": name,
        "display_name": cfg.get("display_name", name),
        "queries": {},
        "dataset_state": dataset_state(driver, cfg),
        "meta": {"iterations": iterations, "warmup": warmup},
    }
    try:
        for qname in ["1hop", "2hop", "3hop", "point_lookup", "indexed_lookup", "aggregation"]:
            query = get_query(qname, name)
            sampler = param_samplers()[qname]
            try:
                results["queries"][qname] = run_workload(
                    driver, query, sampler, iterations=iterations, warmup=warmup
                )
                print(f"  {name}/{qname}: done", flush=True)
            except Exception as exc:
                results["queries"][qname] = {"error": f"{type(exc).__name__}: {exc}"}
                print(f"  {name}/{qname}: FAILED {exc}", flush=True)
    finally:
        close_driver(driver)
    return results


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--platform")
    ap.add_argument("--all", action="store_true")
    ap.add_argument("--iterations", type=int, default=DEFAULTS["iterations"])
    ap.add_argument("--warmup", type=int, default=DEFAULTS["warmup"])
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
        print(f"Benchmarking {cfg['name']} ...", flush=True)
        res = bench_platform(cfg, args.iterations, args.warmup)
        ts = time.strftime("%Y%m%d_%H%M%S")
        out = RESULTS / f"{cfg['name']}_{ts}.json"
        out.write_text(json.dumps(res, indent=2), encoding="utf-8")
        print(f"  wrote {out}", flush=True)


if __name__ == "__main__":
    main()
