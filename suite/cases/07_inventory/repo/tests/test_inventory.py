import pytest

from inventory import Inventory, OutOfStock


def test_add_and_remove():
    inv = Inventory()
    inv.add_stock("A", 5)
    assert inv.remove_stock("A", 2) == 3


def test_cannot_remove_more_than_available():
    inv = Inventory()
    inv.add_stock("A", 2)
    with pytest.raises(OutOfStock):
        inv.remove_stock("A", 3)


def test_failed_removal_changes_nothing():
    inv = Inventory()
    inv.add_stock("A", 2)
    with pytest.raises(OutOfStock):
        inv.remove_stock("A", 3)
    assert inv.available("A") == 2
