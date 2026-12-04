import pytest

from slugs import slugify


@pytest.mark.parametrize("raw,expected", [
    ("a - b", "a-b"),
    ("---x---", "x"),
    ("", ""),
    ("Already-slug", "already-slug"),
    ("C++ rocks", "c-rocks"),
    ("Tabs\tand\nnewlines", "tabs-and-newlines"),
])
def test_edges(raw, expected):
    assert slugify(raw) == expected
