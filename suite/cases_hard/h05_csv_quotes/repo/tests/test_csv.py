from csvlite.reader import parse_line
from csvlite.table import read_table
from csvlite.writer import format_line


def test_plain():
    assert parse_line("a,b,c") == ["a", "b", "c"]


def test_comma_inside_quotes():
    assert parse_line('a,"b,c",d') == ["a", "b,c", "d"]


def test_escaped_quotes():
    assert parse_line('"say ""hi""",x') == ['say "hi"', "x"]


def test_empty_fields():
    assert parse_line(",,") == ["", "", ""]


def test_round_trip():
    fields = ["a,b", 'q"r', "", "plain"]
    assert parse_line(format_line(fields)) == fields


def test_table():
    rows = read_table('name,city\nAnn,"Paris, FR"\n')
    assert rows == [{"name": "Ann", "city": "Paris, FR"}]
