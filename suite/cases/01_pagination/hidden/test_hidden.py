import pytest

from pagination import total_pages


@pytest.mark.parametrize("items,per,expected", [(0, 5, 0), (1, 5, 1), (5, 5, 1), (11, 5, 3), (100, 10, 10), (101, 10, 11)])
def test_total_pages_edges(items, per, expected):
    assert total_pages(items, per) == expected


def test_zero_per_page():
    with pytest.raises(ValueError):
        total_pages(10, 0)
