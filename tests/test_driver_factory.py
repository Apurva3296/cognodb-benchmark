import unittest
from types import SimpleNamespace
from unittest.mock import patch

import redis

from src.driver_factory import FalkorDBDriverAdapter, _DatabaseDriver, _FalkorDBSession


class FakeSession:
    def __init__(self, database=None, fail_on_run=False):
        self.database = database
        self.fail_on_run = fail_on_run
        self.run_calls = 0

    def run(self, query, **params):
        self.run_calls += 1
        if self.fail_on_run:
            raise RuntimeError("Neo.ClientError.Database.DatabaseNotFound")
        return {"query": query, "params": params, "database": self.database}

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False

    def close(self):
        return None


class FakeDriver:
    def __init__(self, failing_database=None):
        self.failing_database = failing_database
        self.session_calls = []
        self.execute_calls = []

    def session(self, **kwargs):
        self.session_calls.append(kwargs)
        database = kwargs.get("database")
        if database == self.failing_database:
            return FakeSession(database=database, fail_on_run=True)
        return FakeSession(database=database)

    def execute_query(self, *args, **kwargs):
        self.execute_calls.append(kwargs)
        database = kwargs.get("database")
        if database == self.failing_database:
            raise RuntimeError("Neo.ClientError.Database.DatabaseNotFound")
        return None

    def verify_connectivity(self):
        return None

    def close(self):
        return None


class DatabaseDriverTests(unittest.TestCase):
    def test_session_falls_back_to_default_when_configured_database_is_missing(self):
        inner = FakeDriver(failing_database="missing-db")
        driver = _DatabaseDriver(inner, "missing-db")

        with driver.session() as session:
            result = session.run("RETURN 1")
            self.assertEqual(result["database"], None)

        self.assertEqual(len(inner.session_calls), 2)
        self.assertEqual(inner.session_calls[0].get("database"), "missing-db")
        self.assertNotIn("database", inner.session_calls[1])

    def test_falkordb_session_retries_after_connection_error(self):
        calls = {"count": 0}

        class FakeGraph:
            def query(self, query, params, timeout=None):
                calls["count"] += 1
                if calls["count"] < 3:
                    raise redis.exceptions.ConnectionError("socket reset")
                return SimpleNamespace(result_set=[{"ok": True}])

        graph_factory = lambda: FakeGraph()
        session = _FalkorDBSession(graph_factory)

        with patch("src.driver_factory.time.sleep", return_value=None):
            result = session.run("RETURN 1")

        self.assertEqual(calls["count"], 3)
        self.assertEqual(result._rows, [{"ok": True}])

    def test_falkordb_session_retries_after_timeout_error(self):
        calls = {"count": 0}

        class FakeGraph:
            def query(self, query, params, timeout=None):
                calls["count"] += 1
                if calls["count"] < 3:
                    raise TimeoutError("timeout reading from socket")
                return SimpleNamespace(result_set=[{"ok": True}])

        graph_factory = lambda: FakeGraph()
        session = _FalkorDBSession(graph_factory)

        with patch("src.driver_factory.time.sleep", return_value=None):
            result = session.run("RETURN 1")

        self.assertEqual(calls["count"], 3)
        self.assertEqual(result._rows, [{"ok": True}])

    def test_falkordb_adapter_uses_longer_socket_timeout(self):
        with patch("falkordb.FalkorDB") as fake_falkordb:
            FalkorDBDriverAdapter(
                host="localhost",
                port=6379,
                username="user",
                password="pass",
            )

        fake_falkordb.assert_called_once_with(
            host="localhost",
            port=6379,
            username="user",
            password="pass",
            ssl=False,
            socket_timeout=310,
            socket_connect_timeout=30,
        )


if __name__ == "__main__":
    unittest.main()
