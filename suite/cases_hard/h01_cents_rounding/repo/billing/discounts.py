"""Discount helpers."""


def discount_cents(amount, percent):
    """Discount in cents for a dollar amount (percent is 0-100)."""
    return int(amount * percent)
