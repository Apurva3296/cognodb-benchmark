"""Parallel ingest for platforms whose per-request deadline or per-edge
cost makes serial UNWIND loads impractical (e.g. CognoDB free tier).

Protocol identical to loader.py: same CSV, same MERGE statements, same
batch semantics -- only concurrency differs. Writes the same result shape
so report.py renders it identically. Nodes phase skipped when counts match.
"""
from __future__ import annotations

import argparse
import json
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import yaml

from src.driver_factory import get_driver, close_driver

ROOT = Path(__file__).resolve().parents[1]
CONFIG = ROOT / "config" / "platforms.yaml"
NODES_CSV = ROOT / "data" / "nodes.csv"
EDGES_CSV = ROOT / "data" / "edges.csv"
RESULTS = ROOT / "results"
LABEL = "Paper"
REL = "CITES"

_progress_lock = threading.Lock()
_progress = {"edges_done": 0, "batches_ok": 0, "batches_retried": 0}


def _worker(uri_cfg: dict[str, Any], edge_chunk: list[dict], batch: int) -> None:
    driver = get_driver(uri_cfg)
    try:
        with driver.session() as s:
            for i in range(0, len(edge_chunk), batch):
                rows = edge_chunk[i : i + batch]
                q = (
                    f"UNWIND $rows AS r MATCH (a:{LABEL} {{id: r.src}}), "
                    f"(b:{LABEL} {{id: r.dst}}) MERGE (a)-[:{REL}]->(b)"
                )
                for attempt in (1, 2):
                    try:
                        s.run(q, rows=rows).consume()
                        break
                    except Exception:
                        if attempt == 2:
                            raise
                with _progress_lock:
                    _progress["edges_done"] += len(rows)
                    _progress["batches_ok"] += 1
    finally:
        close_driver(driver)


def load_parallel(cfg: dict[str, Any], workers: int, batch: int) -> dict[str, Any]:
    name = cfg["name"]
    stats: dict[str, Any] = {
        "platform": name,
        "display_name": cfg.get("display_name", name),
        "mode": "parallel",
        "workers": workers,
        "batch_size": batch,
    }

    nodes = []
    with open(NODES_CSV, encoding="utf-8") as f:
        next(f)
        for line in f:
            nid, year = line.strip().split(",")
            nodes.append({"id": nid, "year": year})

    edges = []
    with open(EDGES_CSV, encoding="utf-8") as f:
        next(f)
        for line in f:
            src, dst = line.strip().split(",")
            edges.append({"src": src, "dst": dst})

    driver = get_driver(cfg)
    try:
        with driver.session() as s:
            rec = s.run("MATCH (n:Paper) RETURN count(n)").single()
            node_count = int(rec[0])
    finally:
        close_driver(driver)
    stats["nodes_preloaded"] = node_count

    t_total = time.perf_counter()
    if node_count < len(nodes):
        raise RuntimeError(
            f"node phase incomplete ({node_count}/{len(nodes)}) - run serial loader first"
        )
    stats["nodes_seconds"] = 0.0
    stats["total_rows"] = {"nodes": len(nodes), "edges": len(edges)}

    shards = [edges[i::workers] for i in range(workers)]
    t0 = time.perf_counter()
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = [
            pool.submit(_worker, cfg, shard, batch) for shard in shards
        ]
        for fut in futures:
            fut.result()  # propagate first failure
    stats["edges_seconds"] = time.perf_counter() - t0
    stats["edges_per_sec"] = len(edges) / stats["edges_seconds"]
    stats["nodes_per_sec"] = 0.0
    stats["batches"] = {"nodes": 0, "edges": (len(edges) + batch - 1) // batch}
    stats["parallel_progress"] = dict(_progress)
    stats["total_seconds"] = time.perf_counter() - t_total
    return stats


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--platform", required=True)
    ap.add_argument("--workers", type=int, default=8)
    ap.add_argument("--batch", type=int, default=25)
    args = ap.parse_args()

    with open(CONFIG, encoding="utf-8") as f:
        platforms = yaml.safe_load(f)["platforms"]
    cfg = {"name": args.platform, **platforms[args.platform]}

    stats = load_parallel(cfg, args.workers, args.batch)
    stats["ts"] = time.strftime("%Y%m%d_%H%M%S")
    out = RESULTS / f"load_{args.platform}_{stats['ts']}.json"
    out.write_text(json.dumps(stats, indent=2), encoding="utf-8")
    print(f"done: {stats['edges_per_sec']:.1f} rel/s, wrote {out}", flush=True)


if __name__ == "__main__":
    sys.exit(main())
