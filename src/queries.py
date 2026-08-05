"""Shared Cypher query set. Every platform runs the identical queries.

Caveat mechanism: if a platform's dialect requires a deviation, add a
platform-specific override keyed by platform name in QUERY_OVERRIDES and
document it in the README's fairness/caveats section.
"""
from __future__ import annotations

QUERIES: dict[str, str] = {
    "1hop": (
        "MATCH (a:Paper {id: $start_id})-[:CITES]->(b) "
        "RETURN b.id AS id LIMIT 50"
    ),
    "2hop": (
        "MATCH (a:Paper {id: $start_id})-[:CITES]->()-[:CITES]->(b) "
        "RETURN DISTINCT b.id AS id LIMIT 50"
    ),
    "3hop": (
        "MATCH (a:Paper {id: $start_id})-[:CITES]->()-[:CITES]->()-[:CITES]->(b) "
        "RETURN DISTINCT b.id AS id LIMIT 50"
    ),
    "point_lookup": (
        "MATCH (a:Paper {id: $start_id}) RETURN a.id AS id, a.year AS year"
    ),
    "indexed_lookup": (
        "MATCH (a:Paper) WHERE a.year = $year "
        "RETURN a.id AS id LIMIT 50"
    ),
    "aggregation": (
        "MATCH (a:Paper)-[:CITES]->(b) "
        "RETURN a.year AS year, count(*) AS c ORDER BY c DESC LIMIT 20"
    ),
}

# name -> {query_name: override_string}. Keep empty unless a platform
# genuinely cannot run the canonical query; log the override.
QUERY_OVERRIDES: dict[str, dict[str, str]] = {}

INDEX_DDL: str = "CREATE INDEX paper_year IF NOT EXISTS FOR (p:Paper) ON (p.year)"

CONSTRAINTS_DDL: list[str] = [
    "CREATE CONSTRAINT paper_id IF NOT EXISTS FOR (p:Paper) REQUIRE p.id IS UNIQUE",
    "CREATE CONSTRAINT paper_id_existence IF NOT EXISTS FOR (p:Paper) REQUIRE p.id IS NOT NULL",
]


def get_query(name: str, platform: str = "default") -> str:
    return QUERY_OVERRIDES.get(platform, {}).get(name, QUERIES[name])
