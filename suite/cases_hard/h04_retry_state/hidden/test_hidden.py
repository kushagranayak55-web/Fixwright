import pytest

from resilience.retry import retry


def test_other_exceptions_propagate_immediately():
    calls = []

    @retry(times=5, exceptions=(ValueError,), sleep=lambda s: None)
    def f():
        calls.append(1)
        raise KeyError("x")

    with pytest.raises(KeyError):
        f()
    assert len(calls) == 1


def test_sleeps_between_attempts_only():
    sleeps = []

    @retry(times=3, delay=0.5, sleep=sleeps.append)
    def f():
        raise ValueError("x")

    with pytest.raises(ValueError):
        f()
    assert sleeps == [0.5, 0.5]


def test_last_error_is_reraised():
    seen = []

    @retry(times=3, sleep=lambda s: None)
    def f():
        seen.append(len(seen))
        raise ValueError(f"attempt {len(seen)}")

    with pytest.raises(ValueError, match="attempt 3"):
        f()


def test_failed_call_does_not_poison_next_call():
    outcomes = iter([ValueError, ValueError, ValueError, "ok"])  # call 1 fails twice; call 2 fails once then works

    @retry(times=2, sleep=lambda s: None)
    def f():
        outcome = next(outcomes)
        if outcome is ValueError:
            raise ValueError("x")
        return outcome

    with pytest.raises(ValueError):
        f()
    assert f() == "ok"


def test_second_call_still_gets_all_retries():
    calls = []

    @retry(times=3, sleep=lambda s: None)
    def f():
        calls.append(1)
        if len(calls) % 3 != 0:
            raise ValueError("x")
        return len(calls)

    assert f() == 3
    assert f() == 6


def test_times_one_means_no_retry_and_name_kept():
    calls = []

    @retry(times=1, sleep=lambda s: None)
    def my_func():
        calls.append(1)
        raise ValueError("x")

    with pytest.raises(ValueError):
        my_func()
    assert len(calls) == 1 and my_func.__name__ == "my_func"
