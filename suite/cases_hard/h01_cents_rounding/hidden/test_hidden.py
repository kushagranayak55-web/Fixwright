import pytest

from billing.discounts import discount_cents
from billing.invoice import line_total_cents
from billing.tax import tax_cents


@pytest.mark.parametrize("price,qty,expected", [(1.15, 1, 115), (0.29, 1, 29), (-0.29, 1, -29), (0.0, 5, 0), (4.35, 3, 1305)])
def test_line_totals(price, qty, expected):
    assert line_total_cents(price, qty) == expected


def test_tax_edges():
    assert tax_cents(0.29, 1.0) == 29
    assert tax_cents(1.15, 1.0) == 115


def test_discount_edges():
    assert discount_cents(1.15, 100) == 115
    assert discount_cents(0.29, 100) == 29
    assert discount_cents(50.0, 0) == 0
