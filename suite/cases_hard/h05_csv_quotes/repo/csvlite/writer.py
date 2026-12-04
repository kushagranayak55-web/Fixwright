"""Minimal CSV writer (correct; shows the intended format)."""


def format_line(fields):
    out = []
    for field in fields:
        if any(ch in field for ch in ',"'):
            field = '"' + field.replace('"', '""') + '"'
        out.append(field)
    return ",".join(out)
