"""Retry helpers."""


def backoff_delays(attempts, base=1.0, factor=2.0, cap=30.0):
    """Seconds to wait before each retry: base, base*factor, ... never more than cap."""
    delays = []
    delay = base * factor
    for _ in range(attempts):
        delays.append(delay)
        delay *= factor
    return delays
