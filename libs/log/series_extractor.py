"""Compilation and extraction for user-defined numeric series patterns."""

import re

NUMBER_PATTERN = r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?"


def compile_pattern(pattern):
    """Compile ``*`` wildcards and one or more ``<N>`` numeric captures."""
    if not pattern or "<N>" not in pattern:
        raise ValueError("A series pattern must contain at least one <N> capture.")

    regex_parts = []
    index = 0
    while index < len(pattern):
        if pattern[index:index + 3] == "<N>":
            regex_parts.append(f"({NUMBER_PATTERN})")
            index += 3
        elif pattern[index] == "*":
            regex_parts.append(".*?")
            index += 1
        else:
            regex_parts.append(re.escape(pattern[index]))
            index += 1

    return re.compile("".join(regex_parts))


def extract_values(compiled_pattern, line):
    """Return all numeric captures from a line, or an empty list."""
    match = compiled_pattern.search(line.rstrip("\r\n"))
    if not match:
        return []
    try:
        return [float(value) for value in match.groups()]
    except (TypeError, ValueError):
        return []


def generate_pattern(log_line, number_string):
    """Generate a literal pattern by replacing the first selected number."""
    index = log_line.find(number_string)
    if index < 0:
        return None
    return (
        log_line[:index]
        + "<N>"
        + log_line[index + len(number_string):]
    )
