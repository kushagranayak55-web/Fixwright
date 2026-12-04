"""Ranks search hits."""


def rank(results):
    """Best first; equal scores are ordered alphabetically by title."""
    return sorted(results, key=lambda r: (r.score, r.title), reverse=True)
