from configmerge import deep_merge


def test_three_levels():
    base = {"a": {"b": {"c": 1, "d": 2}}}
    merged = deep_merge(base, {"a": {"b": {"c": 9}}})
    assert merged == {"a": {"b": {"c": 9, "d": 2}}}
    assert base == {"a": {"b": {"c": 1, "d": 2}}}


def test_override_not_modified():
    override = {"a": {"x": 1}}
    deep_merge({"a": {"y": 2}}, override)
    assert override == {"a": {"x": 1}}


def test_scalar_replaces_dict_and_back():
    assert deep_merge({"a": {"x": 1}}, {"a": 5}) == {"a": 5}
    assert deep_merge({"a": 5}, {"a": {"x": 1}}) == {"a": {"x": 1}}


def test_lists_are_replaced():
    assert deep_merge({"l": [1, 2]}, {"l": [3]}) == {"l": [3]}


def test_empty_inputs():
    assert deep_merge({}, {}) == {}
    assert deep_merge({"a": 1}, {}) == {"a": 1}
