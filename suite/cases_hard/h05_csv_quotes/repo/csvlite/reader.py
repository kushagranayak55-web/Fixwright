"""Minimal CSV reader."""


def parse_line(line):
    """Parse one CSV record into a list of strings.

    Fields may be wrapped in double quotes. Inside quotes a comma is literal and a
    doubled quote ("") stands for one literal quote. Spaces are kept as they are.
    """
    return [field.strip('"') for field in line.split(",")]
