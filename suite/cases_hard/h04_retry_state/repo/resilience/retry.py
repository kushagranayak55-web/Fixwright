"""Retry decorator."""
import functools
import time


def retry(times=3, exceptions=(Exception,), delay=0.0, sleep=time.sleep):
    """Call the function up to `times` times; re-raise the last error.

    Only exceptions listed in `exceptions` are retried (others propagate at once).
    `sleep(delay)` is called between attempts.
    """
    attempts = 0

    def decorator(func):
        @functools.wraps(func)
        def wrapper(*args, **kwargs):
            nonlocal attempts
            while True:
                try:
                    return func(*args, **kwargs)
                except exceptions:
                    attempts += 1
                    if attempts >= times:
                        raise
                    sleep(delay)

        return wrapper

    return decorator
