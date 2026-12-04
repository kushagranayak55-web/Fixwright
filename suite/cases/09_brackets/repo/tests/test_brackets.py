from brackets import is_balanced


def test_ok():
    assert is_balanced("()[]{}") is True


def test_mismatch():
    assert is_balanced("(]") is False


def test_unclosed():
    assert is_balanced("((") is False
