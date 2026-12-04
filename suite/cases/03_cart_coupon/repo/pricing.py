"""Price calculations."""


def apply_coupon(amount, percent):
    """Return amount after a percentage coupon (percent is 0-100)."""
    if not 0 <= percent <= 100:
        raise ValueError("percent must be between 0 and 100")
    return round(amount * (1 - percent / 100), 2)


def add_tax(amount, rate):
    """Return amount with tax added (rate like 0.1 for 10%)."""
    return round(amount * (1 + rate), 2)
