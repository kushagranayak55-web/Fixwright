from search.engine import search

INDEX = {"Zebra": "cats and dogs", "Apple": "cats and dogs", "Mango": "cats only", "Kiwi": "birds"}


def test_best_score_first():
    titles = [r.title for r in search(INDEX, "cats dogs")]
    assert titles[:2] == ["Apple", "Zebra"] or titles[:2] == ["Zebra", "Apple"]
    assert titles[2] == "Mango"


def test_ties_alphabetical():
    assert [r.title for r in search(INDEX, "cats dogs")][:2] == ["Apple", "Zebra"]


def test_limit():
    assert len(search(INDEX, "cats", limit=2)) == 2
