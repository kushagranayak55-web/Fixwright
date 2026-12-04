from counter import top_words, word_frequency


def test_case_insensitive():
    assert word_frequency("Hello, hello World") == {"hello": 2, "world": 1}


def test_plain():
    assert word_frequency("a b a") == {"a": 2, "b": 1}


def test_top_words_basic():
    assert top_words("x y y z z z", 2) == [("z", 3), ("y", 2)]
