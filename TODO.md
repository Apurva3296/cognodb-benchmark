# TODO - Security & Hygiene Pass (pre-submission)

## Steps
- [x] Sanitize `.env.example` - replace real credentials with placeholders
- [x] Remove 6 debug/probe files (aura_probe_loader, aura_probe_names, aura_session_truth, debug_aura, probe_aura_db, probe_factory_aura)
- [x] Update stale README sections (7 Results, 10 Status, duplicate numbering)
- [x] Verify README covers: overview, dataset, platform selection, fairness methodology, query workloads, benchmark methodology, results summary, caveats, reproduction, installation, environment variables, folder structure
- [x] Repository-wide secret scan (passwords, URIs with credentials, tokens)
- [x] Leave all changes uncommitted for final review
