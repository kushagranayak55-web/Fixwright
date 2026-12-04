from retry import backoff_delays


def test_cap_applies():
    assert backoff_delays(6, cap=10.0) == [1.0, 2.0, 4.0, 8.0, 10.0, 10.0]


def test_default_cap():
    assert max(backoff_delays(10)) == 30.0


def test_factor_one():
    assert backoff_delays(3, base=2.0, factor=1.0) == [2.0, 2.0, 2.0]


def test_cap_below_base():
    assert backoff_delays(2, base=5.0, cap=3.0) == [3.0, 3.0]
