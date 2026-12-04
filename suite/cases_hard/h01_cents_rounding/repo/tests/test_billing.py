from billing.discounts import discount_cents
from billing.invoice import invoice_total_cents, line_total_cents
from billing.tax import tax_cents


def test_line_total():
    assert line_total_cents(19.99, 1) == 1999


def test_invoice_total():
    assert invoice_total_cents([(19.99, 1), (0.29, 1)]) == 2028


def test_tax():
    assert tax_cents(19.99, 0.1) == 200


def test_discount():
    assert discount_cents(19.99, 10) == 200
