# Benchmark report

Generated: 2026-08-05T18:05:56.182704

## Single-client latency (p50, ms)

| Platform | 1hop | 2hop | 3hop | point_lookup | indexed_lookup | aggregation |
| --- | --- | --- | --- | --- | --- | --- |
| cognodb | 319.58 ms | 318.95 ms | 318.82 ms | 316.76 ms | 328.13 ms | 960.16 ms |
| neo4j_aura | 98.09 ms | 96.85 ms | 97.47 ms | 99.11 ms | 97.98 ms | 136.60 ms |
| memgraph_cloud | 1731.09 ms | 1732.11 ms | 1734.36 ms | 1735.49 ms | 1647.72 ms | 1329.05 ms |
| falkordb_cloud | 100.19 ms | 99.66 ms | 100.98 ms | 99.75 ms | 99.22 ms | 479.27 ms |
| neo4j_local | 7.65 ms | 9.94 ms | 7.67 ms | 6.58 ms | 12.36 ms | 224.60 ms |

## Ingest throughput & schema parity (fairness check)

| Platform | vCPU / RAM (actual) | Nodes loaded | Edges loaded | Load time | Ingest throughput (rel/s) | Unique constraint on Paper.id | Index on Paper.year | Notes |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| CognoDB | 0.5 vCPU (advertised) / 256MB (advertised - VERIFY against actual container) | 27,769 | 352,768 | 0s + 74516s | 84,669 n/s / 5 rel/s | yes | yes | neo4j-style IF NOT EXISTS DDL |
| Neo4j AuraDB Free | TBD - record from console / TBD - record from console | 27,769 | 352,768 | 0s + 59s | 211,173 n/s / 6,020 rel/s | yes | yes | neo4j-style IF NOT EXISTS DDL |
| Memgraph Cloud | TBD - record from console / TBD - record from console | 27,769 | 352,768 | 2s + 15537s | 14,246 n/s / 23 rel/s | yes | yes | neo4j-style IF NOT EXISTS DDL |
| FalkorDB Cloud | TBD - record from console / TBD - record from console | 27,769 | 352,768 | 0s + 55605s | 333,915 n/s / 6 rel/s | no | no | index/constraint DDL failed (ResponseError) |
| Neo4j Community (Docker, capped) | 0.5 vCPU (docker --cpus=0.5) / 512MB (empirical floor; 256MB attempt OOM-killed - see results/attempts.json) | 27,769 | 352,768 | 50s + 115s | 550 n/s / 3,072 rel/s | yes | yes | neo4j-style IF NOT EXISTS DDL |
| Neo4j Community (self-hosted, 256MB attempt) | 0.5 vCPU / 256MB (advertised-parity target) | 27,769 | 352,768 | 84s + 273s | 331 n/s / 1,294 rel/s | yes | yes | First ingest completed but at 2-3x lower throughput than the 512MB floor (331 vs 550 n/s, 1294 vs 3072 rel/s). Re-load OOM-killed (OOMKilled=true). Does NOT represent a completed benchmark run - preserved as evidence of the advertised-cap failure mode. |

## Concurrency throughput (ops/s)

| Platform | 1 worker | 10 workers | 40 workers |
| --- | --- | --- | --- |
| cognodb | 2.74 ops/s | 29.04 ops/s | 117.51 ops/s |
| neo4j_aura | 8.33 ops/s | err (ClientError: {code: Neo.ClientError.Database.DatabaseNotFound} {message: Database d3508016 not found}) | err (ClientError: {code: Neo.ClientError.Database.DatabaseNotFound} {message: Database d3508016 not found}) |
| memgraph_cloud | 0.34 ops/s | 5.28 ops/s | 16.00 ops/s |
| falkordb_cloud | 9.97 ops/s | 85.59 ops/s | 99.73 ops/s |
| neo4j_local | 81.81 ops/s | 88.46 ops/s | 98.83 ops/s |

![latency](charts/latency_by_hops.png)

![throughput](charts/throughput_by_concurrency.png)
