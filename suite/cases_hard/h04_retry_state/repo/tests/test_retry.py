import pytest

from resilience.retry import retry


def no_sleep(_seconds):
    pass


def test_retries_then_succeeds():
    calls = []

    @retry(times=3, sleep=no_sleep)
    def flaky():
        calls.append(1)
        if len(calls) < 3:
            raise ValueError("boom")
        return "ok"

    assert flaky() == "ok"
    assert len(calls) == 3


def test_each_call_gets_fresh_attempts():
    calls = []

    @retry(times=2, sleep=no_sleep)
    def flaky():
        calls.append(1)
        if len(calls) % 2 == 1:
            raise ValueError("first try of every call fails")
        return "ok"

    assert flaky() == "ok"
    assert flaky() == "ok"
    assert flaky() == "ok"


def test_gives_up_and_reraises():
    @retry(times=2, sleep=no_sleep)
    def always():
        raise KeyError("nope")

    with pytest.raises(KeyError):
        always()
