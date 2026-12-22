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
