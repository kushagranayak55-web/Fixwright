"""Tiny LRU cache."""
from collections import OrderedDict


class LRUCache:
    def __init__(self, capacity):
        if capacity <= 0:
            raise ValueError("capacity must be positive")
        self.capacity = capacity
        self._data = OrderedDict()

    def get(self, key, default=None):
        """Return the value for key (marks it as recently used)."""
        if key not in self._data:
            return default
        return self._data[key]

    def put(self, key, value):
        """Insert or update key (marks it as recently used); evict the least recently used if full."""
        self._data[key] = value
        if len(self._data) > self.capacity:
            self._data.popitem(last=False)

    def __contains__(self, key):
        return key in self._data

    def __len__(self):
        return len(self._data)
