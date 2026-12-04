from configmerge import deep_merge


def test_flat():
    assert deep_merge({"a": 1}, {"b": 2}) == {"a": 1, "b": 2}


def test_nested_keeps_other_keys():
    merged = deep_merge({"db": {"host": "a", "port": 1}}, {"db": {"host": "b"}})
    assert merged == {"db": {"host": "b", "port": 1}}


def test_base_not_modified():
    base = {"a": 1}
    deep_merge(base, {"a": 2})
    assert base == {"a": 1}
