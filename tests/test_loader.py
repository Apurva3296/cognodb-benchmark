import unittest
from types import SimpleNamespace
from unittest.mock import patch

from src.loader import _run_with_retry


class RetryableError(RuntimeError):
    pass


class FakeSession:
    def __init__(self, driver):
        self.driver = driver

    def run(self, query, **params):
        self.driver.attempts += 1
        if self.driver.attempts <= self.driver.fail_count:
            raise RetryableError("temporary failure")
        return SimpleNamespace(consume=lambda: None)

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False


class FakeDriver:
    def __init__(self, fail_count: int):
        self.fail_count = fail_count
        self.session_calls = 0
        self.attempts = 0

    def session(self):
        self.session_calls += 1
        return FakeSession(self)


class LoaderRetryTests(unittest.TestCase):
    def test_run_with_retry_retries_transient_errors(self):
        driver = FakeDriver(fail_count=3)

        with patch("src.loader.time.sleep", return_value=None):
            _run_with_retry(driver, "RETURN 1", max_attempts=4)

        self.assertEqual(driver.session_calls, 4)


if __name__ == "__main__":
    unittest.main()
