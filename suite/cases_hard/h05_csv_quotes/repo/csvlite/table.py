"""Header + rows on top of the line parser."""
from csvlite.reader import parse_line


def read_table(text):
    """Return a list of dicts keyed by the header row."""
    lines = [ln for ln in text.splitlines() if ln.strip()]
    header = parse_line(lines[0])
    return [dict(zip(header, parse_line(ln))) for ln in lines[1:]]
