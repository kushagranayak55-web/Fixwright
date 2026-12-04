"""Invoice totals (all results in integer cents)."""


def line_total_cents(unit_price, quantity):
    """Total for one invoice line, in cents."""
    return int(unit_price * quantity * 100)


def invoice_total_cents(lines):
    """lines: iterable of (unit_price, quantity)."""
    return sum(line_total_cents(price, qty) for price, qty in lines)
