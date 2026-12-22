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


@pytest.mark.parametrize("newline", ["\r", "\n", "\r\n"])
@pytest.mark.parametrize("sep", ["\u2028", "\u2029", "\x85"])
def test_unicode_inside_value(tmp_path, newline, sep):
    path = tmp_path / "unicode.yml"
    value = "left" + sep + "right"
    path.write_bytes(newline.join(["l_japanese:", f' A: "{value}"', ' B: "old"']).encode())
    assert core.update_localization_value(path, "B", "edited")
    assert value in core.read_localization_text(path)
    assert core.upsert_localization_values(path, {"C": "new"}) == 1
    assert core.parse_localization_file(path)[1] == {"A": value, "B": "edited", "C": "new"}


@pytest.mark.parametrize("content", [b"{", b"null", b"[]", b""])
@pytest.mark.parametrize("chinese", [False, True])
def test_bad_cache_preserved(tmp_path, content, chinese):
    cache = tmp_path / "cache.json"
    cache.write_bytes(content)
    lang = "simp_chinese" if chinese else "english"
    source = tmp_path / f"a_l_{lang}.yml"
    source.write_text(f"l_{lang}:\n")
    translate = core.run_chinese_basis_translation if chinese else core.run_translation
    with pytest.raises(ValueError) as error:
        translate(source, tmp_path / "out", cache_path=cache, auto_qa=False)
    assert core.i18n.t("u9.cache_unreadable") in str(error.value)
    assert cache.read_bytes() == content


def test_cache_read_error(tmp_path, monkeypatch):
    cache = tmp_path / "cache.json"
    assert core.load_cache(cache) == {}
    core.save_cache(cache, {"a": "b"})
    assert core.load_cache(cache) == {"a": "b"}

    def fail(path):
        raise PermissionError()

    monkeypatch.setattr(Path, "read_bytes", fail)
    with pytest.raises(ValueError):
        core.load_cache(cache)


@pytest.mark.parametrize("lang", ["english", "simp_chinese"])
@pytest.mark.parametrize("body", ["", "  # comment\r\n", "broken row"])
def test_r1472_skip(tmp_path, lang, body, capsys):
    source = tmp_path / f"mod_l_{lang}.yml"
    source.write_text(f"\ufeffl_{lang}:\r\n{body}")
    dest = tmp_path / "out"
    target = dest / "japanese/mod_l_japanese.yml"
    target.parent.mkdir(parents=True)
    target.write_bytes(b"original")
    if lang == "english":
        core.run_translation(source, dest, auto_qa=False)
    else:
        with pytest.raises(RuntimeError, match=core.i18n.t("u9.no_chinese_yaml")):
            core.run_chinese_basis_translation(source, dest, auto_qa=False)
    assert target.read_bytes() == b"original"
    key = "u9.invalid_source_rows" if body == "broken row" else "u9.empty_source"
    assert core.i18n.t(key) in capsys.readouterr().out


def test_r1472_qa_no_placeholder(tmp_path, monkeypatch):
    source = tmp_path / "mod_l_english.yml"
    source.write_text("l_english: # header\n # comment")
    target = tmp_path / "missing.yml"
    monkeypatch.setattr(core, "_replace_translation", lambda *a, **kw: pytest.fail("unexpected write"))
    result = core.auto_repair_qa_pairs([{"source": source, "target": target}], backup_root=tmp_path)
    assert result["failures"][0]["message"] == core.i18n.t("u9.empty_source")
    assert not target.exists()


def test_r1472_empty_value_is_entry(tmp_path):
    source = tmp_path / "mod_l_english.yml"
    source.write_text('l_english:\n key:0 ""\n')
    dest = tmp_path / "out"
    core.run_translation(source, dest, auto_qa=False)
    assert core.parse_localization_file(dest / "japanese/mod_l_japanese.yml")[1] == {"key": ""}


def test_r1472_guard_before_processing_and_repair(tmp_path):
    source = tmp_path / "mod_l_english.yml"
    source.write_text("l_english:\n# comment\n")
    target = tmp_path / "mod_l_japanese.yml"
    target.write_bytes(b"original")
    with pytest.raises(ValueError) as result:
        core.process_file(source, target, "", "", "japanese", {}, 1, False)
    assert str(result.value) == core.i18n.t("u9.empty_source")
    assert target.read_bytes() == b"original"
    with pytest.raises(ValueError) as result:
        core.qa_file_with_auto_repair(target, source)
    assert str(result.value) == core.i18n.t("u9.empty_source")
    assert target.read_bytes() == b"original"
