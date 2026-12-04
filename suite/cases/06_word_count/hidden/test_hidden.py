from counter import top_words, word_frequency
from tokenizer import tokenize


def test_tokenize_lowercases():
    assert tokenize("The CAT") == ["the", "cat"]


def test_top_words_mixed_case():
    assert top_words("the cat The dog the end", 1) == [("the", 3)]


def test_ties_alphabetical():
    assert top_words("Banana apple BANANA Apple cherry", 2) == [("apple", 2), ("banana", 2)]


def test_apostrophes_and_digits():
    assert word_frequency("Don't stop, DON'T 42 42") == {"don't": 2, "stop": 1, "42": 2}
