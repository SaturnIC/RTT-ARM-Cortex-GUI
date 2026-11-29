import pytest

from libs.log.series_extractor import compile_pattern, extract_values, generate_pattern


@pytest.mark.parametrize("text,expected", [
    ("value=-2.5", [-2.5]),
    ("value=.5", [0.5]),
    ("value=5.", [5.0]),
    ("value=1e-3", [0.001]),
    ("value=+12", [12.0]),
])
def test_numeric_formats(text, expected):
    assert extract_values(compile_pattern("value=<N>"), text) == expected


def test_multiple_captures_wildcards_and_punctuation():
    pattern = generate_pattern("sensor[1].v=1e-3 sensor[2].v=-2.5", "1e-3")
    # Select both numbers by replacing the second literal as a user would in the UI.
    pattern = pattern.replace("-2.5", "<N>")
    compiled = compile_pattern(pattern)
    assert extract_values(compiled, "sensor[1].v=1e-3 sensor[2].v=-2.5") == [0.001, -2.5]
    assert extract_values(compile_pattern("*value=<N>"), "prefix value=42 suffix") == [42.0]


def test_pattern_requires_a_capture_and_ignores_nonmatching_lines():
    with pytest.raises(ValueError):
        compile_pattern("no capture")
    assert extract_values(compile_pattern("value=<N>"), "value=unknown") == []
