from pathlib import Path

import pytest

import translator_core as core


def test_atomic_edit(tmp_path, monkeypatch):
    path = tmp_path / "訳 文.yml"
    path.write_bytes(b'l_japanese:\n A: "old"\n')
    original = path.read_bytes()

    def fail(*args):
        raise OSError("replace failed")

    with monkeypatch.context() as patch:
        patch.setattr(Path, "replace", fail)
        with pytest.raises(OSError, match="replace failed"):
            core.update_localization_value(path, "A", "new")
    assert path.read_bytes() == original
    assert list(tmp_path.iterdir()) == [path]
    assert core.update_localization_value(path, "A", "new")
    assert core.parse_localization_file(path)[1] == {"A": "new"}


@pytest.mark.parametrize("content", [b"", b"\xef\xbb\xbf", b" \r\n"])
def test_empty_source(tmp_path, content, capsys):
    source = tmp_path / "mod_l_english.yml"
    source.write_bytes(content)
    dest = tmp_path / "out"
    target = dest / "japanese/mod_l_japanese.yml"
    target.parent.mkdir(parents=True)
    target.write_bytes(b"original")
    core.run_translation(source, dest, auto_qa=False)
    assert target.read_bytes() == b"original"
    assert core.i18n.t("u9.empty_source") in capsys.readouterr().out


@pytest.mark.parametrize("bulk", [False, True])
def test_duplicate_updates_last_read_row(tmp_path, bulk):
    path = tmp_path / "dup.yml"
    path.write_text('l_japanese:\n A: "first"\n A: "last"\n')
    assert core.parse_localization_file(path)[1]["A"] == "last"
    if bulk:
        assert core.upsert_localization_values(path, {"A": "edited"}) == 1
    else:
        assert core.update_localization_value(path, "A", "edited")
    _, entries, lines = core.parse_localization_file(path)
    assert entries["A"] == "edited"
    assert lines[1] == ' A: "first"'
