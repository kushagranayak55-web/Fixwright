import pytest

from inventory import Inventory, OutOfStock


def test_remove_exactly_all():
    inv = Inventory()
    inv.add_stock("A", 4)
    assert inv.remove_stock("A", 4) == 0
    assert inv.available("A") == 0


def test_unknown_sku():
    inv = Inventory()
    with pytest.raises(OutOfStock):
        inv.remove_stock("nope", 1)
    assert inv.available("nope") == 0


def test_out_of_stock_is_value_error():
    assert issubclass(OutOfStock, ValueError)


def test_invalid_qty_still_value_error():
    inv = Inventory()
    inv.add_stock("A", 1)
    with pytest.raises(ValueError):
        inv.remove_stock("A", 0)
