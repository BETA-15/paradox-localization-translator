import pytest
import translator_core as core


@pytest.mark.parametrize("value", ['Gun 6" Mk.I', 'Wind 7"', '"Part one', 'Part two"',
                                   'Say "#P $X$#!" now', 'Turn "#1" there', 'Hi " #Y [Root.Name]#!" here'])
@pytest.mark.parametrize("tail", ["", ' # "tag"', ' # note "unclosed'])
def test_whole_value(value, tail):
    match = core.parse_line(' b:0 "' + value + '"' + tail)
    assert match and match.group("value") == value and match.group("trailing") == tail


@pytest.mark.parametrize("value", ['Say "#P $X$#!" now', 'Turn "#1" there', 'Hi " #Y [Root.Name]#!" here'])
@pytest.mark.parametrize("tail", ["", ' # "tag"', ' # note "unclosed'])
def test_color_is_not_a_comment(value, tail):
    assert core.parse_line(' b:0 "' + value + tail) is None


@pytest.mark.parametrize("value", ['#P "north"#!', 'Read "#P North"#! today', 'Say "#P $X$#!" now', 'Go "#1" by sea'])
def test_quote_by_markup_uses_outer_boundary(value):
    m = core.parse_line(' k:0 "' + value + '" # "ref"')
    assert m and m.group("value") == value
    assert m.group("trailing") == ' # "ref"'
    assert core.parse_line(' k:0 "' + value) is None


@pytest.mark.parametrize("suffix", ['#note "reference"', ' #label"', ' #tag "comment"'])
def test_compact_annotation_is_never_included_in_value(suffix):
    match = core.parse_line(' k:0 "Keep"' + suffix)
    assert not match or match.group("value") == "Keep" and match.group("trailing") == suffix
