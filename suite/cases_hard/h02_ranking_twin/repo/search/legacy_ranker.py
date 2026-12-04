"""Old ranking implementation kept for reference. Not used anywhere any more."""


def rank(results):
    """Best first; equal scores are ordered alphabetically by title."""
    return sorted(results, key=lambda r: (r.score, r.title), reverse=True)


def rank_by_title(results):
    """Alphabetical by title, ignoring scores."""
    return sorted(results, key=lambda r: r.title)
