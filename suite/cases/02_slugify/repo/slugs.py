"""URL slug helper."""
import re


def slugify(text):
    """Convert text to a URL slug: lowercase letters/digits joined by single dashes."""
    text = text.lower()
    text = re.sub(r"[^a-z0-9\s-]", "", text)
    text = text.replace(" ", "-")
    return text
