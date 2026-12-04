from slugs import slugify


def test_simple():
    assert slugify("Hello World") == "hello-world"


def test_messy_spaces():
    assert slugify("  Hello   World!! ") == "hello-world"


def test_symbols_removed():
    assert slugify("Rock & Roll 101") == "rock-roll-101"
