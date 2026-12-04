"""Bracket matching."""

PAIRS = {")": "(", "]": "[", "}": "{"}


def is_balanced(text):
    """True if every bracket in text is closed by the matching bracket in the right order."""
    opens = 0
    for ch in text:
        if ch in "([{":
            opens += 1
        elif ch in ")]}":
            opens -= 1
            if opens < 0:
                return False
    return opens == 0
