from csvlite.reader import parse_line


def test_trailing_empty_field():
    assert parse_line("a,") == ["a", ""]


def test_quoted_empty():
    assert parse_line('""') == [""]
    assert parse_line('"",x') == ["", "x"]


def test_spaces_preserved():
    assert parse_line(' a , b ') == [" a ", " b "]


def test_quote_runs():
    assert parse_line('"a""""b"') == ['a""b']
    assert parse_line('"""x"""') == ['"x"']


def test_empty_line_is_one_empty_field():
    assert parse_line("") == [""]


def test_only_commas_inside_quotes():
    assert parse_line('",,",",,"') == [",,", ",,"]
