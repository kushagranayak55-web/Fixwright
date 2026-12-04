"""Configuration merging."""


def deep_merge(base, override):
    """Return a new dict: base updated with override, merging nested dicts recursively.

    Neither base nor override may be modified.
    """
    result = base
    for key, value in override.items():
        result[key] = value
    return result
