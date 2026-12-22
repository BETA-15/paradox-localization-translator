"""PARADOX_TRANSLATOR_DATA_ROOT で置き場所を決めた開発版が、配布版の保存場所の記録を書き換えないこと（v0.13.1）。"""
import os
from types import SimpleNamespace

import pytest

import i18n
import main

LOCATOR = (".config", "paradox-localization-translator", "location.json")


def _record_calls(monkeypatch):
    calls = []
    monkeypatch.setattr(main.subprocess, "run", lambda *a, **k: calls.append(a))
    return calls


@pytest.mark.skipif(os.name == "nt", reason="Windows はレジストリに書く")
def test_preference_is_not_saved_when_env_decides_the_root(monkeypatch, tmp_path):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("PARADOX_TRANSLATOR_DATA_ROOT", str(tmp_path / "dev-data"))
    calls = _record_calls(monkeypatch)
    main._save_data_root_preference(tmp_path / "elsewhere")
    assert calls == []
    assert not tmp_path.joinpath(*LOCATOR).exists()


@pytest.mark.skipif(os.name == "nt", reason="Windows はレジストリに書く")
def test_preference_is_saved_without_env(monkeypatch, tmp_path):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.delenv("PARADOX_TRANSLATOR_DATA_ROOT", raising=False)
    calls = _record_calls(monkeypatch)
    main._save_data_root_preference(tmp_path / "elsewhere")
    assert calls or tmp_path.joinpath(*LOCATOR).exists()


def test_change_button_explains_env_instead_of_moving(monkeypatch, tmp_path):
    monkeypatch.setenv("PARADOX_TRANSLATOR_DATA_ROOT", str(tmp_path / "dev-data"))
    shown = []
    monkeypatch.setattr(main.messagebox, "showinfo", lambda *a, **k: shown.append(a))
    monkeypatch.setattr(main.filedialog, "askdirectory",
                        lambda *a, **k: pytest.fail("フォルダを選ばせてはいけない"))
    fake = SimpleNamespace(_active_file_operation_names=lambda: [], data_root_move_thread=None)
    main.App.change_data_root(fake)
    assert shown and shown[0][1] == i18n.t('u5.storage_env_override', env="PARADOX_TRANSLATOR_DATA_ROOT")


def test_env_override_note_exists_in_every_language():
    for lang in i18n.UI_LANGUAGES:
        text = i18n.strings(lang).get('u5.storage_env_override', '')
        assert "{env}" in text, lang


def test_r1546_ignore_os_metadata(tmp_path):
    old, new = tmp_path / "old", tmp_path / "new"
    nested = old / "data" / "nested"
    nested.mkdir(parents=True)
    new.mkdir()
    (new / ".DS_Store").write_bytes(b"keep")
    for folder in (old, nested):
        for name in (".DS_Store", "THUMBS.DB", "Desktop.INI"):
            (folder / name).write_bytes(b"ignore")
    (nested / ".settings").write_bytes(b"copy")
    main._copy_data_root_tree(old, new)
    assert (new / ".DS_Store").read_bytes() == b"keep"
    assert {p.name for p in new.iterdir()} == {".DS_Store", "data"}
    copied = new / "data" / "nested"
    assert [p.name for p in copied.iterdir()] == [".settings"]
    assert (copied / ".settings").read_bytes() == b"copy"


@pytest.mark.parametrize("conflict", ["second", ".settings"])
def test_r1546_collision_before_any_copy(tmp_path, conflict):
    old, new = tmp_path / "old", tmp_path / "new"
    old.mkdir()
    new.mkdir()
    (old / "first").write_text("first")
    (old / conflict).write_text("old")
    (new / conflict).write_text("new")
    with pytest.raises(FileExistsError):
        main._copy_data_root_tree(old, new)
    assert not (new / "first").exists()
    assert (new / conflict).read_text() == "new"


def test_r1546_copy_failure(tmp_path, monkeypatch):
    old, new = tmp_path / "old", tmp_path / "new"
    old.mkdir()
    new.mkdir()
    (old / "a").write_text("original")
    (new / "existing").write_text("safe")

    def fail(*args):
        raise PermissionError()

    monkeypatch.setattr(main.shutil, "copy2", fail)
    with pytest.raises(OSError) as error:
        main._copy_data_root_tree(old, new)
    assert i18n.t("u9.storage_partial") in str(error.value)
    assert (new / "existing").read_text() == "safe"
    assert (old / "a").read_text() == "original"


def test_r1546_probe(tmp_path):
    probe = tmp_path / ".write_test"
    probe.write_text("keep")
    assert main._is_writable_dir(tmp_path)
    assert list(tmp_path.iterdir()) == [probe]
    assert probe.read_text() == "keep"


@pytest.mark.parametrize("windows", [True, False])
def test_r1546_registration_failure(monkeypatch, tmp_path, windows):
    shown = []
    monkeypatch.setattr(main, "_data_root_env_override", lambda: False)
    monkeypatch.setattr(main, "os", SimpleNamespace(name="nt" if windows else "posix"))
    monkeypatch.setattr(main.sys, "platform", "darwin")
    def refuse(*args, **kwargs):
        raise PermissionError("registration refused")
    monkeypatch.setitem(main.sys.modules, "winreg", SimpleNamespace(HKEY_CURRENT_USER=1, CreateKey=refuse))
    monkeypatch.setattr(main.subprocess, "run", lambda *a, **kw: refuse() if kw["check"] else None)
    monkeypatch.setattr(main, "_configure_data_root", lambda *_: pytest.fail("switched"))
    monkeypatch.setattr(main, "record_error", lambda *a, **kw: None)
    monkeypatch.setattr(main.messagebox, "showerror", lambda title, msg: shown.append(msg))
    main.App._apply_data_root_change(SimpleNamespace(), tmp_path, tmp_path / "copy", True, "", [])
    assert shown and "registration refused" in shown[0] and "copy" in shown[0]
