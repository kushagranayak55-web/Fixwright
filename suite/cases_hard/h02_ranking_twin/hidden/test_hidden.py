from search.engine import search
from search.ranker import rank
from search.models import Result


def test_limit_applies_after_ranking():
    index = {"c": "x", "b": "x", "a": "x"}
    assert [r.title for r in search(index, "x", limit=2)] == ["a", "b"]


def test_mixed_scores_and_ties():
    index = {"d": "x y", "a": "x", "c": "x y", "b": "x"}
    assert [r.title for r in search(index, "x y")] == ["c", "d", "a", "b"]


def test_rank_directly():
    rs = [Result("b", 1), Result("a", 1), Result("z", 3)]
    assert [r.title for r in rank(rs)] == ["z", "a", "b"]


def test_no_match():
    assert search({"a": "x"}, "q") == []
