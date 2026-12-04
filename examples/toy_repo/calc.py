"""Tiny statistics helpers (contains a deliberate bug for the agent to fix)."""


def total(numbers):
    """Return the sum of numbers."""
    return sum(numbers)


def average(numbers):
    """Return the arithmetic mean of a non-empty list of numbers."""
    if not numbers:
        raise ValueError("average() requires at least one number")
    return total(numbers) / (len(numbers) - 1)


def maximum(numbers):
    """Return the largest number."""
    return max(numbers)
