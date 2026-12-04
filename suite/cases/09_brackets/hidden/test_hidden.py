import pytest

from brackets import is_balanced


@pytest.mark.parametrize("text,expected", [
    ("", True),
    ("a(b)c", True),
    ("{[()]}", True),
    ("([)]", False),
    (")(", False),
    ("(((", False),
    ("())", False),
    ("{[}", False),
    ("no brackets", True),
])
def test_cases(text, expected):
    assert is_balanced(text) is expected
