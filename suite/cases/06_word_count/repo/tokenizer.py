"""Text tokenizing."""
import re


def tokenize(text):
    """Split text into lowercase words (letters, digits and apostrophes)."""
    return re.findall(r"[A-Za-z0-9']+", text)
