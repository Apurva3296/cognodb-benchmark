# Support email to CognoDB (draft, ready to send)

TO: [CognoDB support address - check console / website]
SUBJECT: CognoDB Assignment Benchmark - free-tier ingest throughput ~4.3 edges/s and Neo.TransientError.General.OutOfTimeError

BODY:

Hi CognoDB team,

I'm benchmarking CognoDB's free tier as part of a technical assessment
(comparing it against Neo4j AuraDB Free, Memgraph Cloud, FalkorDB Cloud, and a
resource-capped self-hosted Neo4j Community). I've hit what looks like a hard
ingest ceiling and want to confirm whether it's expected behavior before I
report it.

Setup: SNAP cit-HepTh citation network, 27,769 nodes / 352,768 directed edges,
loaded via batched UNWIND + MERGE (also tried CREATE; identical results).

Observed (bolt:// connection, single session):
- ~200 ms per edge inserted, linear in batch size
- ~4.3 edges/s sustained throughput, regardless of batch size (25/50/100/200)
  or concurrency (1 vs 8 parallel sessions)
- Batch sizes >= 50 rows intermittently fail with:
  {code: Neo.TransientError.General.OutOfTimeError} {message: context deadline exceeded}
- A trivial RETURN 1 takes ~1.6 s round trip

At 4.3 edges/s, the full 352,768-edge load takes ~23 hours, which seems far
outside the envelope a 256 MB / 0.5 vCPU free tier should need for this data
size. Questions:

1. Is this ingest rate expected at the free tier, or is something misconfigured
   on my side (driver, batch shape, transaction settings)?
2. Is there a recommended ingest path for bulk loads (e.g. LOAD CSV, different
   statement shape, per-transaction hints)?
3. Is the OutOfTimeError deadline configurable?

For reproducibility: I use the official neo4j Python driver 5.28.2 (CognoDB
announces itself as "CognoDB/0.1.0" in the Bolt handshake, which the driver
rejects without a product-allowlist shim - I've patched that locally).

I'd be happy to share the benchmark harness (public repo) or reproduce with any
settings you recommend. If I don't hear back before my submission deadline I'll
report the measured numbers as-is with a note that the issue was reported.

Thanks,
[Your name]
[Harness repo URL]
