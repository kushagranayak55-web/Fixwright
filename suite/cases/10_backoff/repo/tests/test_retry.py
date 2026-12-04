from retry import backoff_delays


def test_first_delay_is_base():
    assert backoff_delays(3) == [1.0, 2.0, 4.0]


def test_zero_attempts():
    assert backoff_delays(0) == []


def test_custom_base_and_factor():
    assert backoff_delays(3, base=0.5, factor=3.0) == [0.5, 1.5, 4.5]
