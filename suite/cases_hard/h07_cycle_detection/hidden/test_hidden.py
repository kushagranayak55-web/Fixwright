import pytest

from deps.errors import CycleError
from deps.resolver import install_order


def test_error_lists_the_packages():
    with pytest.raises(CycleError) as info:
        install_order({"a": ["b"], "b": ["a"], "c": []})
    assert info.value.nodes == ["a", "b"]
    assert "a" in str(info.value) and "b" in str(info.value)


def test_three_cycle():
    with pytest.raises(CycleError) as info:
        install_order({"x": ["y"], "y": ["z"], "z": ["x"]})
    assert info.value.nodes == ["x", "y", "z"]


def test_diamond_still_works():
    graph = {"app": ["a", "b"], "a": ["core"], "b": ["core"], "core": []}
    assert install_order(graph) == ["core", "a", "b", "app"]


def test_empty_graph():
    assert install_order({}) == []
