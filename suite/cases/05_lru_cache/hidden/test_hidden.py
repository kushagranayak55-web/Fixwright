from lru import LRUCache


def test_put_existing_refreshes():
    c = LRUCache(2)
    c.put("a", 1)
    c.put("b", 2)
    c.put("a", 10)
    c.put("c", 3)
    assert "a" in c and "b" not in c
    assert c.get("a") == 10


def test_capacity_one():
    c = LRUCache(1)
    c.put("a", 1)
    c.put("b", 2)
    assert "a" not in c and c.get("b") == 2 and len(c) == 1


def test_size_never_exceeds_capacity():
    c = LRUCache(3)
    for i in range(10):
        c.put(i, i)
        c.get(i - 1)
    assert len(c) == 3


def test_missing_get_does_not_insert():
    c = LRUCache(2)
    c.get("zzz")
    assert len(c) == 0
