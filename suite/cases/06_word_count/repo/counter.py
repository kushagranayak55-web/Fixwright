"""Word statistics."""
from tokenizer import tokenize


def word_frequency(text):
    """Map each word to how many times it occurs."""
    freq = {}
    for word in tokenize(text):
        freq[word] = freq.get(word, 0) + 1
    return freq


def top_words(text, n=3):
    """The n most common words as (word, count); ties are sorted alphabetically."""
    ranked = sorted(word_frequency(text).items(), key=lambda kv: (-kv[1], kv[0]))
    return ranked[:n]
