"""Download and preprocess SNAP cit-HepTh into universal loader input.

Produces:
  data/nodes.csv  (id, year)   - synthetic year 1992..2003 (HepTh real range)
  data/edges.csv  (src, dst)   - directed CITES edge list, deduped, no self-loops
"""
from __future__ import annotations

import gzip
import io
import random
import sys
import urllib.request
from pathlib import Path

DATA_DIR = Path(__file__).resolve().parent
URL = "https://snap.stanford.edu/data/cit-HepTh.txt.gz"
NODES_CSV = DATA_DIR / "nodes.csv"
EDGES_CSV = DATA_DIR / "edges.csv"
SEED = 42
YEAR_MIN, YEAR_MAX = 1992, 2003


def main() -> None:
    raw = DATA_DIR / "cit-HepTh.txt.gz"
    if not raw.exists():
        print(f"Downloading {URL} ...", flush=True)
        with urllib.request.urlopen(URL, timeout=120) as resp, open(raw, "wb") as f:
            f.write(resp.read())
    else:
        print(f"Using cached {raw}", flush=True)

    edges: set[tuple[int, int]] = set()
    with gzip.open(raw, "rt", encoding="utf-8", errors="replace") as f:
        for line in f:
            if line.startswith("#"):
                continue
            parts = line.split()
            if len(parts) < 2:
                continue
            src, dst = int(parts[0]), int(parts[1])
            if src != dst:
                edges.add((src, dst))

    srcs = {e[0] for e in edges}
    dsts = {e[1] for e in edges}
    nodes = sorted(srcs | dsts)
    rng = random.Random(SEED)
    years = {n: rng.randint(YEAR_MIN, YEAR_MAX) for n in nodes}

    print(f"raw lines -> {len(edges):,} deduped, self-loop-free directed edges; "
          f"{len(nodes):,} unique nodes", flush=True)

    with open(NODES_CSV, "w", newline="") as f:
        f.write("id,year\n")
        for n in nodes:
            f.write(f"{n},{years[n]}\n")
    with open(EDGES_CSV, "w", newline="") as f:
        f.write("src,dst\n")
        for s, d in sorted(edges):
            f.write(f"{s},{d}\n")

    print(f"Wrote {NODES_CSV} ({len(nodes):,} rows)", flush=True)
    print(f"Wrote {EDGES_CSV} ({len(edges):,} rows)", flush=True)


if __name__ == "__main__":
    sys.exit(main())
