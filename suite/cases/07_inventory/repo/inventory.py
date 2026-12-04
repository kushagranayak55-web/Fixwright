"""Warehouse inventory."""


class OutOfStock(ValueError):
    """Raised when more items are requested than available."""


class Inventory:
    def __init__(self):
        self._stock = {}

    def add_stock(self, sku, qty):
        if qty <= 0:
            raise ValueError("qty must be positive")
        self._stock[sku] = self._stock.get(sku, 0) + qty

    def remove_stock(self, sku, qty):
        """Remove qty items and return the new level. Raise OutOfStock if not enough."""
        if qty <= 0:
            raise ValueError("qty must be positive")
        self._stock[sku] = self._stock.get(sku, 0) - qty
        return self._stock[sku]

    def available(self, sku):
        return self._stock.get(sku, 0)
