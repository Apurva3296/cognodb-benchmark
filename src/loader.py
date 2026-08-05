"""Batched UNWIND loader + DDL setup with per-platform fallbacks.

Usage:
  python -m src.loader --all
  python -m src.loader --platform neo4j_local
"""
from __future__ import annotations

import argparse
import json
import time
from pathlib import Path
from typing import Any, Iterable

import yaml

from .driver_factory import close_driver, get_driver

ROOT = Path(__file__).resolve().parents[1]
CONFIG = ROOT / "config" / "platforms.yaml"
NODES_CSV = ROOT / "data" / "nodes.csv"
EDGES_CSV = ROOT / "data" / "edges.csv"
BATCH = 1000
LABEL = "Paper"
REL = "CITES"


def _read_csv(path: Path) -> Iterable[dict[str, Any]]:
    with open(path, encoding="utf-8") as f:
        header = next(f).strip().split(",")
        for line in f:
            values = line.strip().split(",")
            yield {k: v for k, v in zip(header, values)}


def setup_ddl(driver) -> dict[str, bool | str]:
    """Best-effort index + constraint creation; returns structured status.

    Dialect chain: neo4j 5 syntax -> memgraph-style constraint + simple
    index -> index only (FalkorDB) -> recorded failure. Each step is logged
    so schema parity is visible, not assumed.
    """
    status = {"constraint_ok": False, "index_ok": False, "note": ""}
    attempts = [
        (
            "CREATE CONSTRAINT paper_id IF NOT EXISTS FOR (p:Paper) REQUIRE p.id IS UNIQUE",
            "CREATE INDEX paper_year IF NOT EXISTS FOR (p:Paper) ON (p.year)",
            "neo4j-style IF NOT EXISTS DDL",
        ),
        (
            "CREATE CONSTRAINT ON (p:Paper) ASSERT p.id IS UNIQUE",
            "CREATE INDEX ON :Paper(year)",
            "memgraph-style constraint + simple index",
        ),
    ]
    for constraint_ddl, index_ddl, note in attempts:
        try:
            with driver.session() as s:
                s.run(constraint_ddl).consume()
                s.run(index_ddl).consume()
            status.update(constraint_ok=True, index_ok=True, note=note)
            return status
        except Exception:
            continue
    try:
        with driver.session() as s:
            s.run("CREATE INDEX ON :Paper(year)").consume()
        status.update(index_ok=True,
                      note="simple CREATE INDEX ON :Paper(year) only; "
                           "no uniqueness constraint (fallback)")
        return status
    except Exception as exc:
        status["note"] = f"index/constraint DDL failed ({type(exc).__name__})"
        return status


_current_phase = "unknown"


def _count(driver, query: str) -> int:
    with driver.session() as s:
        rec = s.run(query).single()
        return int(rec[0]) if rec else 0


def _run_with_retry(driver, query: str, max_attempts: int = 3, retry_delay: float = 1.0, **params) -> None:
    """Retry each batch across fresh sessions when transient failures appear.

    Free-tier services sometimes drop sessions or hit temporary service
    interruptions mid-load. MERGE is idempotent, so a retried batch is safe.

    The transaction scope is intentionally kept to a single batch attempt.
    This avoids Memgraph's conflicting-transaction rejection on long-lived
    sessions that carry many sequential batch writes.
    """
    for attempt in range(1, max_attempts + 1):
        try:
            with driver.session() as session:
                session.run(query, **params).consume()
            return
        except Exception:
            if attempt == max_attempts:
                raise
            time.sleep(retry_delay * attempt)


def load_platform(cfg: dict[str, Any], resume: bool = False) -> dict[str, Any]:
    global _current_phase
    name = cfg["name"]
    driver = get_driver(cfg)
    batch = int(cfg.get("batch_size", BATCH))
    edge_batch = int(cfg.get("edge_batch_size", batch))
    stats: dict[str, Any] = {
        "platform": name, "batches": {}, "total_rows": {}, "batch_size": batch,
        "edge_batch_size": edge_batch,
    }
    try:
        _current_phase = "ddl"
        ddl = setup_ddl(driver)
        stats["ddl"] = ddl

        nodes = list(_read_csv(NODES_CSV))
        _current_phase = "nodes"
        t0 = time.perf_counter()
        if resume and _count(driver, f"MATCH (p:{LABEL}) RETURN count(p)") >= len(nodes):
            stats["nodes_skipped_resume"] = True
        else:
            for i in range(0, len(nodes), batch):
                chunk = nodes[i : i + batch]
                _run_with_retry(
                    driver,
                    f"UNWIND $rows AS r "
                    f"MERGE (p:{LABEL} {{id: r.id}}) "
                    f"SET p.year = toInteger(r.year)",
                    max_attempts=3,
                    retry_delay=1.0,
                    rows=chunk,
                )
        stats["batches"]["nodes"] = (len(nodes) + batch - 1) // batch
        stats["total_rows"]["nodes"] = len(nodes)
        stats["nodes_seconds"] = time.perf_counter() - t0

        edges = list(_read_csv(EDGES_CSV))
        _current_phase = "edges"
        t0 = time.perf_counter()
        for i in range(0, len(edges), edge_batch):
            chunk = edges[i : i + edge_batch]
            _run_with_retry(
                driver,
                f"UNWIND $rows AS r "
                f"MATCH (a:{LABEL} {{id: r.src}}), (b:{LABEL} {{id: r.dst}}) "
                f"MERGE (a)-[:{REL}]->(b)",
                max_attempts=3,
                retry_delay=1.0,
                rows=chunk,
            )
        stats["batches"]["edges"] = (len(edges) + edge_batch - 1) // edge_batch
        stats["total_rows"]["edges"] = len(edges)
        stats["edges_seconds"] = time.perf_counter() - t0

        stats["nodes_per_sec"] = len(nodes) / stats["nodes_seconds"]
        stats["edges_per_sec"] = len(edges) / stats["edges_seconds"]
    finally:
        close_driver(driver)
    return stats


def load_all(cfgs: list[dict[str, Any]], resume: bool = False) -> None:
    for cfg in cfgs:
        print(f"Loading into {cfg['name']} ...", flush=True)
        try:
            stats = load_platform(cfg, resume=resume)
            stats["ts"] = time.strftime("%Y%m%d_%H%M%S")
            out = ROOT / "results" / f"load_{stats['platform']}_{stats['ts']}.json"
            out.write_text(json.dumps(stats, indent=2), encoding="utf-8")
            print(
                f"  nodes: {stats['total_rows']['nodes']:,} in {stats['nodes_seconds']:.1f}s "
                f"({stats['nodes_per_sec']:,.0f}/s) | "
                f"edges: {stats['total_rows']['edges']:,} in {stats['edges_seconds']:.1f}s "
                f"({stats['edges_per_sec']:,.0f}/s) | ddl: {stats['ddl']['note']}",
                flush=True,
            )
            print(f"  wrote {out}", flush=True)
        except Exception as exc:
            failure = {
                "platform": cfg["name"],
                "display_name": cfg.get("display_name", cfg["name"]),
                "status": "failed",
                "phase": _current_phase,
                "error": f"{type(exc).__name__}: {exc}",
                "ts": time.strftime("%Y%m%d_%H%M%S"),
            }
            out = ROOT / "results" / f"load_{cfg['name']}_{failure['ts']}.json"
            out.write_text(json.dumps(failure, indent=2), encoding="utf-8")
            print(f"  FAILED: {failure['error']} (recorded in {out})", flush=True)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--platform")
    ap.add_argument("--all", action="store_true")
    ap.add_argument("--resume", action="store_true",
                    help="skip node phase when node count already matches")
    args = ap.parse_args()

    with open(CONFIG, encoding="utf-8") as f:
        platforms = yaml.safe_load(f)["platforms"]
    cfgs = [{"name": k, **v} for k, v in platforms.items()]
    if args.platform:
        cfgs = [c for c in cfgs if c["name"] == args.platform]
    if args.all and not args.platform:
        pass
    if not cfgs:
        raise SystemExit("no platform selected")
    load_all(cfgs, resume=args.resume)


if __name__ == "__main__":
    main()
