import pytest

from deps.errors import CycleError
from deps.resolver import install_order


def test_chain():
    assert install_order({"app": ["lib"], "lib": ["core"], "core": []}) == ["core", "lib", "app"]


def test_alphabetical_when_ready_together():
    assert install_order({"b": [], "a": [], "c": ["a", "b"]}) == ["a", "b", "c"]


def test_missing_key_dependency_included():
    assert install_order({"app": ["lib"]}) == ["lib", "app"]


def test_cycle_raises():
    with pytest.raises(CycleError):
        install_order({"a": ["b"], "b": ["a"]})


def test_self_dependency_raises():
    with pytest.raises(CycleError):
        install_order({"a": ["a"]})
