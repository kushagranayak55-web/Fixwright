import pytest

from pagination import get_page, total_pages


def test_exact_multiple():
    assert total_pages(9, 3) == 3


def test_partial_last_page():
    assert total_pages(10, 3) == 4


def test_get_page():
    assert get_page([1, 2, 3, 4, 5], 2, 2) == [3, 4]


def test_bad_page():
    with pytest.raises(ValueError):
        get_page([1], 0, 2)
