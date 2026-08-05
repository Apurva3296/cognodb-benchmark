"""Aggregate results/*.json into markdown tables + PNG charts."""
from __future__ import annotations

import argparse
import json
import statistics
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt

ROOT = Path(__file__).resolve().parents[1]
RESULTS = ROOT / "results"
CHARTS = ROOT / "docs" / "charts"

HOP_QUERIES = ["1hop", "2hop", "3hop"]
ALL_QUERIES = ["1hop", "2hop", "3hop", "point_lookup", "indexed_lookup", "aggregation"]
PLATFORM_ORDER = ["cognodb", "neo4j_aura", "memgraph_cloud", "falkordb_cloud", "neo4j_local"]


def _latest(pattern: str) -> list[Path]:
    files = sorted(RESULTS.glob(pattern), key=lambda p: p.stat().st_mtime, reverse=True)
    return files


def _load_all(pattern: str) -> dict[str, dict]:
    """Latest successful run per platform, skipping any failed/errored runs."""
    out: dict[str, dict] = {}
    for p in _latest(pattern):
        data = json.loads(p.read_text(encoding="utf-8"))
        # Skip failed runs so a later failed attempt never shadows an earlier
        # successful load (e.g. FalkorDB transient socket timeout post-load).
        if data.get("status") == "failed" or "error" in data:
            continue
        key = data.get("platform", p.stem.split("_")[0])
        out.setdefault(key, data)
    return out


def _bench_results() -> dict[str, dict]:
    """Benchmark latency results only (files carrying a 'queries' section)."""
    out: dict[str, dict] = {}
    for p in _latest("*.json"):
        data = json.loads(p.read_text(encoding="utf-8"))
        if "queries" not in data:
            continue
        key = data.get("platform", p.stem.split("_")[0])
        out.setdefault(key, data)
    return out


def _state_label(plat: str, ds: dict) -> str:
    """Append a data-integrity caveat to a platform's display label.

    Detects both under-count (partial load) and over-count (duplicated edges
    from a non-idempotent reload) directly from edges vs. total_edges, so a
    stale baked-in partial_load flag never hides a genuine discrepancy.
    """
    edges = ds.get("edges")
    total = ds.get("total_edges")
    if isinstance(edges, int) and isinstance(total, int) and edges != total:
        if edges > total:
            return f"{plat} (over-count: {edges:,}/{total:,} edges)"
        return f"{plat} (partial: {edges:,}/{total:,} edges)"
    if ds.get("partial_load"):
        total = total or 0
        return f"{plat} (partial: {edges or 0:,}/{total:,} edges)"
    return plat


def _fmt(v) -> str:
    if isinstance(v, dict) and "error" in v:
        return v["error"]
    if isinstance(v, dict) and "p50" in v:
        return f"{v['p50']:.2f} ms"
    return str(v)


def latency_table() -> str:
    results = _bench_results()
    rows: list[str] = [
        "| Platform | " + " | ".join(ALL_QUERIES) + " |",
        "| --- |" + " --- |" * len(ALL_QUERIES),
    ]
    for plat in PLATFORM_ORDER:
        if plat not in results:
            continue
        cells = [_fmt(results[plat].get("queries", {}).get(q)) for q in ALL_QUERIES]
        label = plat
        ds = results[plat].get("dataset_state", {})
        if ds.get("partial_load"):
            label = f"{plat} (partial: {ds.get('edges', 0):,}/{ds.get('total_edges', 0):,} edges)"
        rows.append(f"| {label} | " + " | ".join(cells) + " |")
    return "\n".join(rows)


def concurrency_table() -> str:
    results = _load_all("concurrency_*.json")
    rows: list[str] = ["| Platform | 1 worker | 10 workers | 40 workers |",
                       "| --- | --- | --- | --- |"]
    for plat in PLATFORM_ORDER:
        if plat not in results:
            continue
        cells = []
        for w in ["1", "10", "40"]:
            lvl = results[plat].get("levels", {}).get(w, {})
            if "ops_per_s" in lvl:
                cells.append(f"{lvl['ops_per_s']:.2f} ops/s")
            elif "error" in lvl:
                cells.append(f"err ({lvl['error']})")
            else:
                cells.append("n/a")
        label = plat
        ds = results[plat].get("dataset_state", {})
        if ds.get("partial_load"):
            label = f"{plat} (partial)"
        rows.append(f"| {label} | " + " | ".join(cells) + " |")
    return "\n".join(rows)


def _platform_configs() -> dict[str, dict]:
    cfg_file = ROOT / "config" / "platforms.yaml"
    with open(cfg_file, encoding="utf-8") as f:
        import yaml

        return yaml.safe_load(f)["platforms"]


def _attempts() -> list[dict]:
    p = RESULTS / "attempts.json"
    if not p.exists():
        return []
    return json.loads(p.read_text(encoding="utf-8"))["rows"]


def schema_parity_table() -> str:
    """Per-platform ingest + DDL fairness table.

    Every configured platform renders a row (pending until data exists),
    every recorded attempt renders a permanent row, and no failed run is
    ever deleted or replaced silently.
    """
    loads = _load_all("load_*.json")
    configs = _platform_configs()
    rows: list[str] = [
        "| Platform | vCPU / RAM (actual) | Nodes loaded | Edges loaded | Load time | Ingest throughput (rel/s) | Unique constraint on Paper.id | Index on Paper.year | Notes |",
        "| --- | --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    ok = lambda v: "yes" if v is True else ("no" if v is False else "n/a")

    def render(name: str, display: str, res: str, data: dict | None) -> None:
        if data is None:
            rows.append(f"| {display} | {res} | - | - | - | - | n/a | n/a | awaiting credentials/run |")
            return
        if "total_rows" not in data:
            notes = data.get("error") or data.get("status") or "no data recorded"
            rows.append(f"| {display} | {res} | - | - | - | - | n/a | n/a | {notes} |")
            return
        ddl = data.get("ddl", {})
        notes = data.get("notes") or data.get("status") or ddl.get("note", "n/a")
        rows.append(
            f"| {display} | {res} | {data['total_rows']['nodes']:,} | "
            f"{data['total_rows']['edges']:,} | "
            f"{data['nodes_seconds']:.0f}s + {data['edges_seconds']:.0f}s | "
            f"{data['nodes_per_sec']:,.0f} n/s / {data['edges_per_sec']:,.0f} rel/s | "
            f"{ok(ddl.get('constraint_ok'))} | {ok(ddl.get('index_ok'))} | "
            f"{notes} |"
        )

    for plat in PLATFORM_ORDER:
        cfg = configs.get(plat, {})
        render(plat, cfg.get("display_name", plat),
               f"{cfg.get('cpu', 'TBD')} / {cfg.get('ram', 'TBD')}",
               loads.get(plat))

    for att in _attempts():
        render(att.get("platform"), att.get("display_name"),
               f"{att.get('cpu', 'TBD')} / {att.get('ram', 'TBD')}", att)
    return "\n".join(rows)


def _plot_latency() -> Path:
    results = _bench_results()
    fig, ax = plt.subplots(figsize=(8, 5))
    for plat in PLATFORM_ORDER:
        if plat not in results:
            continue
        p50s = [results[plat]["queries"].get(q, {}).get("p50") for q in HOP_QUERIES]
        if all(isinstance(v, (int, float)) for v in p50s):
            ax.plot(HOP_QUERIES, p50s, marker="o", label=plat)
    ax.set_ylabel("p50 latency (ms)")
    ax.set_xlabel("query (hop depth)")
    ax.set_yscale("log")
    ax.legend()
    ax.set_title("Latency by hop depth (lower is better)")
    fig.tight_layout()
    out = CHARTS / "latency_by_hops.png"
    fig.savefig(out, dpi=150)
    plt.close(fig)
    return out


def _plot_throughput() -> Path:
    results = _load_all("concurrency_*.json")
    fig, ax = plt.subplots(figsize=(8, 5))
    for plat in PLATFORM_ORDER:
        if plat not in results:
            continue
        levels = results[plat].get("levels", {})
        ws = [int(w) for w in levels if "ops_per_s" in levels[w]]
        ops = [levels[w]["ops_per_s"] for w in levels if "ops_per_s" in levels[w]]
        if not ws:
            continue
        ax.plot(ws, ops, marker="o", label=plat)
    ax.set_ylabel("throughput (ops/s)")
    ax.set_xlabel("workers")
    ax.legend()
    ax.set_title("Throughput by concurrency (higher is better)")
    fig.tight_layout()
    out = CHARTS / "throughput_by_concurrency.png"
    fig.savefig(out, dpi=150)
    plt.close(fig)
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--charts", action="store_true")
    args = ap.parse_args()

    CHARTS.mkdir(exist_ok=True, parents=True)
    report = ["# Benchmark report",
              "",
              f"Generated: {Path(__import__('datetime').datetime.now().isoformat())}",
              "", "## Single-client latency (p50, ms)", "",
              latency_table(), "",
              "## Ingest throughput & schema parity (fairness check)", "",
              schema_parity_table(), "",
              "## Concurrency throughput (ops/s)", "",
              concurrency_table(), ""]
    if args.charts:
        p1 = _plot_latency()
        p2 = _plot_throughput()
        report += [f"![latency](charts/{p1.name})", "", f"![throughput](charts/{p2.name})", ""]
    body = "\n".join(report)
    out = ROOT / "docs" / "REPORT.md"
    out.write_text(body, encoding="utf-8")
    print(f"wrote {out}")


if __name__ == "__main__":
    main()
