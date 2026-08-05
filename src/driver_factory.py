"""Universal driver factory: one entry point for all five platforms."""
from __future__ import annotations

import logging
import os
import ssl
import time
from pathlib import Path
from typing import Any

import redis
from dotenv import load_dotenv
from neo4j import GraphDatabase

ROOT = Path(__file__).resolve().parents[1]
load_dotenv(ROOT / ".env")

log = logging.getLogger("cognodb-bench.driver")

_ALLOWED_PRODUCTS = ("Neo4j/", "CognoDB/")

_original_check = None
_shim_installed = False


def _check_supported_server_product(agent: str) -> None:
    if not agent.startswith(_ALLOWED_PRODUCTS):
        raise __import__("neo4j").exceptions.UnsupportedServerProduct(agent)
    if not agent.startswith("Neo4j/"):
        log.info("accepting non-Neo4j server product: %s", agent)


def _install_product_shim_if_needed(cfg):
    """CognoDB announces 'CognoDB/x.y.z' in the Bolt handshake; the stock
    driver rejects any agent not starting with 'Neo4j/'. CognoDB explicitly
    mimics the Neo4j driver interface, so this strictness check is bypassed
    for the allow-listed products and the server agent is logged. The check
    name is imported by value into each bolt-protocol module, so it must be
    rebound in every one of them.

    The shim is installed lazily only when the caller is building a CognoDB
    driver, so Aura, Memgraph, and local Neo4j keep the driver's original
    safety check intact.
    """
    global _original_check, _shim_installed
    if cfg.get("driver") != "cognodb" or _shim_installed:
        return

    import neo4j._sync.io._common as sync_common
    import neo4j._async.io._common as async_common

    _original_check = sync_common.check_supported_server_product

    for mod in (sync_common, async_common):
        mod.check_supported_server_product = _check_supported_server_product
    for bolt in ("_bolt3", "_bolt4", "_bolt5"):
        import importlib

        for root in ("neo4j._sync.io", "neo4j._async.io"):
            mod = importlib.import_module(f"{root}.{bolt}")
            mod.check_supported_server_product = _check_supported_server_product

    _shim_installed = True


class _FalkorDBResult:
    """Duck-types the subset of the neo4j Result interface this codebase uses."""

    def __init__(self, result_set):
        self._rows = result_set or []

    def consume(self):
        return self

    def single(self):
        return self._rows[0] if self._rows else None

    def __iter__(self):
        return iter(self._rows)


class _FalkorDBSession:
    QUERY_TIMEOUT_MS = 300_000  # generous GRAPH.QUERY timeout for slow tiers

    def __init__(self, get_graph_fn):
        self._get_graph = get_graph_fn

    def run(self, query, **params):
        # falkordb-py's .query() takes a single params dict; loader/bench_runner
        # call session.run(query, **kwargs) -- unpack any 'rows'/'start_id'/etc.
        last_exc = None
        for attempt in range(3):
            try:
                graph = self._get_graph()
                result = graph.query(query, params, timeout=self.QUERY_TIMEOUT_MS)
                return _FalkorDBResult(result.result_set)
            except (redis.exceptions.ConnectionError, TimeoutError, ConnectionAbortedError, ConnectionResetError) as exc:
                last_exc = exc
                time.sleep(1.5 * (attempt + 1))
                continue
            except Exception as exc:
                raise exc
        if last_exc is not None:
            raise last_exc
        raise RuntimeError("falkordb session failed without a captured exception")

    def close(self):
        pass

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        self.close()


class FalkorDBDriverAdapter:
    """Presents a neo4j-driver-shaped interface backed by falkordb-py (RESP)."""

    def __init__(self, host, port, username, password, graph_name="cognodb_bench", use_ssl=False):
        self._conn_kwargs = dict(
            host=host,
            port=port,
            username=username,
            password=password,
            ssl=use_ssl,
            socket_timeout=310,
            socket_connect_timeout=30,
        )
        self._graph_name = graph_name
        self._db = None
        self._connect()

    def _connect(self):
        from falkordb import FalkorDB

        self._db = FalkorDB(**self._conn_kwargs)

    def _get_graph(self):
        try:
            return self._db.select_graph(self._graph_name)
        except Exception:
            self._connect()
            return self._db.select_graph(self._graph_name)

    def session(self, **kwargs):
        return _FalkorDBSession(self._get_graph)

    def verify_connectivity(self):
        self._get_graph().query("RETURN 1")

    def close(self):
        try:
            self._db.close()
        except Exception:
            pass


def get_driver(cfg: dict[str, Any]):
    _install_product_shim_if_needed(cfg)

    uri = os.environ[cfg["uri_env"]]
    user = os.environ.get(cfg["user_env"]) if cfg.get("user_env") else None
    password = os.environ[cfg["password_env"]]

    if cfg.get("driver") == "falkordb":
        from urllib.parse import unquote, urlparse

        parsed = urlparse(uri)
        fd_user = unquote(parsed.username) if parsed.username else (user or "default")
        fd_password = unquote(parsed.password) if parsed.password else password
        driver = FalkorDBDriverAdapter(
            host=parsed.hostname,
            port=parsed.port,
            username=fd_user,
            password=fd_password,
            use_ssl=parsed.scheme == "rediss",
        )
    else:
        driver = GraphDatabase.driver(uri, auth=(user or "neo4j", password))

    if cfg.get("database"):
        driver = _DatabaseDriver(driver, cfg["database"])
    return driver


def close_driver(driver) -> None:
    try:
        driver.close()
    except Exception:
        pass


class _DatabaseSession:
    def __init__(self, driver, inner_session, database: str | None, requested_database: str | None):
        self._driver = driver
        self._session = inner_session
        self._database = database
        self._requested_database = requested_database

    @staticmethod
    def _should_fallback_to_default(exc: Exception) -> bool:
        message = str(exc).lower()
        return (
            "database" in message
            and (
                "not found" in message
                or "does not exist" in message
                or "doesn't exist" in message
                or "databasenotfound" in message
            )
        )

    def _fallback_to_default(self):
        if not self._requested_database:
            raise RuntimeError("no database configured for fallback")
        try:
            self._session.close()
        except Exception:
            pass
        # Create a session WITHOUT the forced database name. The previous
        # implementation called self._driver.session() which re-forced the
        # database through _DatabaseDriver.session(), so the fallback never
        # actually escaped the broken database selection under concurrency.
        self._session = self._driver._session_no_database()
        self._requested_database = None
        return self._session

    def run(self, query, **params):
        try:
            return self._session.run(query, **params)
        except Exception as exc:
            if self._requested_database and self._should_fallback_to_default(exc):
                self._fallback_to_default()
                return self._session.run(query, **params)
            raise

    def execute_read(self, *args, **kwargs):
        try:
            return self._session.execute_read(*args, **kwargs)
        except Exception as exc:
            if self._requested_database and self._should_fallback_to_default(exc):
                self._fallback_to_default()
                return self._session.execute_read(*args, **kwargs)
            raise

    def execute_write(self, *args, **kwargs):
        try:
            return self._session.execute_write(*args, **kwargs)
        except Exception as exc:
            if self._requested_database and self._should_fallback_to_default(exc):
                self._fallback_to_default()
                return self._session.execute_write(*args, **kwargs)
            raise

    def close(self):
        return self._session.close()

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        try:
            self._session.__exit__(exc_type, exc, tb)
        except Exception:
            pass
        return False

    def __getattr__(self, item):
        return getattr(self._session, item)


class _DatabaseDriver:
    """Wraps a neo4j driver so every session() defaults to a specific
    database (AuraDB Free names its database after the instance ID and
    has no 'neo4j' database)."""

    def __init__(self, driver, database: str):
        self._driver = driver
        self._database = database

    def session(self, **kwargs):
        requested_database = kwargs.get("database", self._database)
        if "database" not in kwargs and self._database:
            kwargs["database"] = self._database
        try:
            inner_session = self._driver.session(**kwargs)
        except Exception as exc:
            if kwargs.get("database") and self._should_fallback_to_default(exc):
                kwargs.pop("database", None)
                inner_session = self._driver.session(**kwargs)
                requested_database = None
            else:
                raise
        return _DatabaseSession(self._driver, inner_session, self._database, requested_database)

    def _session_no_database(self):
        """Create a session without forcing any database name. Used by
        _DatabaseSession._fallback_to_default() so the fallback genuinely
        drops the database selection instead of recreating it."""
        return self._driver.session()

    def execute_query(self, *args, **kwargs):
        kwargs.setdefault("database", self._database)
        try:
            return self._driver.execute_query(*args, **kwargs)
        except Exception as exc:
            if kwargs.get("database") and self._should_fallback_to_default(exc):
                kwargs.pop("database", None)
                return self._driver.execute_query(*args, **kwargs)
            raise

    @staticmethod
    def _should_fallback_to_default(exc: Exception) -> bool:
        message = str(exc).lower()
        return (
            "database" in message
            and (
                "not found" in message
                or "does not exist" in message
                or "doesn't exist" in message
                or "databasenotfound" in message
            )
        )

    def verify_connectivity(self):
        return self._driver.verify_connectivity()

    def close(self):
        return self._driver.close()


def test_connection(driver) -> None:
    driver.verify_connectivity()


_ = ssl  # reserved for future TLS tweaks per platform
