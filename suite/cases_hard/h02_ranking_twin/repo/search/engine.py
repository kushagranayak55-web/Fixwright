"""Tiny search engine."""
from search.models import Result
from search.ranker import rank


def search(index, query, limit=10):
    """index maps title -> text. Score = number of query words contained in the text."""
    words = query.lower().split()
    hits = []
    for title, text in index.items():
        score = sum(1 for word in words if word in text.lower())
        if score:
            hits.append(Result(title, score))
    return rank(hits)[:limit]
