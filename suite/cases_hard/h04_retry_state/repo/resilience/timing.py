"""Small timing helpers."""


def retry_after_seconds(header_value, default=1.0):
    """Parse a Retry-After header value into seconds."""
    try:
        return max(0.0, float(header_value))
    except (TypeError, ValueError):
        return default
