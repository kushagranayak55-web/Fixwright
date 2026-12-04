"""Tax helpers."""


def tax_cents(amount, rate):
    """Tax in cents on a dollar amount at the given rate (0.2 means 20%)."""
    return int(amount * rate * 100)
