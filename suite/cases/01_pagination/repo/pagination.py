"""Pagination helpers."""


def total_pages(total_items, per_page):
    """Number of pages needed to show total_items, per_page at a time."""
    if per_page <= 0:
        raise ValueError("per_page must be positive")
    return total_items // per_page


def get_page(items, page, per_page):
    """Return the items on a 1-indexed page."""
    if page < 1:
        raise ValueError("page must be >= 1")
    start = (page - 1) * per_page
    return items[start:start + per_page]
