import pytest
import translator_core as core


@pytest.mark.parametrize('n', range(9))
def test_closing_quote_requires_even_backslash_run(n):
    line = ' b:0 "South' + '\\' * n + '"'
    parsed = core.parse_line(line)
    if n % 2:
        assert parsed is None
        assert core._source_issue([line])[1] == [1]
    else:
        assert parsed.group("value") == "South" + "\\" * n


@pytest.mark.parametrize("line", [
    r' b:0 "South \"Sea\"',
    r' b:0 "South \"Sea\" # note "ref"',
    ' b:0 "South "Sea" coast',
    ' b:0 "South # note "ref"',
])
def test_broken_closing_quote_preserves_edited_output(tmp_path, monkeypatch, line):
    src = tmp_path / "s_l_english.yml"
    src.write_text('l_english:\n a:0 "North"\n' + line)
    dst = tmp_path / "out/japanese/s_l_japanese.yml"
    dst.parent.mkdir(parents=True)
    dst.write_bytes(b'edited\r\n')
    sent = []
    def answer(url, model, jobs, *a, **kw):
        sent.append(1)
        return ["訳"] * len(jobs)
    monkeypatch.setattr(core, "translate_batch", answer)
    result = core.run_translation(src, tmp_path / "out", auto_qa=False)
    assert not sent and result["skipped"] == 1 and dst.read_bytes() == b'edited\r\n'
    assert "s_l_english.yml:3" in result["file_errors"][0]["message"]


@pytest.mark.parametrize("value", [
    r'South \"Sea\"', 'South "Sea" coast', 'Two "A" and "B"', 'East "Sea"',
    'Go #P north#!', 'Name #1', '', '$NAME$ [Root.GetName]', r'Path\\', r'Path\\\"',
    r'He said \"#P yes#!\"', 'He said "yes" and left #1',
])
def test_valid_row_comment_and_roundtrip(tmp_path, value):
    path = tmp_path / "s_l_japanese.yml"
    comment = '  # comment "unclosed'
    line = f' b:0 "{value}"{comment}'
    path.write_text('l_japanese:\n' + line)
    parsed = core.parse_line(line)
    assert parsed and parsed.group('value') == value
    assert parsed.group('trailing') == comment
    assert core.parse_localization_file(path)[1] == {"b": value}
    assert core.update_localization_value(path, "b", value)
    assert path.read_text().endswith(comment + "\n")
    assert core.parse_localization_file(path)[1]["b"] == core.escape_localization_value(value)


@pytest.mark.parametrize("n", range(1, 7))
def test_writer_does_not_escape_outer_quote(tmp_path, n):
    path = tmp_path / "s_l_japanese.yml"
    value = 'say "ok" ' + '\\' * n
    core.upsert_localization_values(path, {"b": value})
    assert core.parse_localization_file(path)[1]["b"] == r'say \"ok\" ' + '\\' * (n + n % 2)
