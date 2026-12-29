import pytest
import translator_core as core


@pytest.mark.parametrize("basis", [False, True])
def test_same_language_collision_not_silent(tmp_path, monkeypatch, basis):
    lang = "simp_chinese" if basis else "english"
    root = tmp_path / "source"
    (root / lang).mkdir(parents=True)
    name = f"mod_l_{lang}.yml"
    (root / name).write_text(f'l_{lang}:\n a:0 "Open the gate"\n')
    (root / lang / name).write_text(f'l_{lang}:\n b:0 "Close the gate"\n')
    monkeypatch.setattr(core, "translate_batch", lambda *a, **kw: ["門の訳"])
    run = core.run_chinese_basis_translation if basis else core.run_translation
    out = tmp_path / "out"
    result = run(root, out, auto_qa=False)
    entries = core.parse_localization_file(out / "japanese/mod_l_japanese.yml")[1]
    assert len(entries) == 1
    assert result.get("skipped", 0) == 1


@pytest.mark.parametrize("basis", [False, True])
def test_case_variant_follows_output_filesystem(tmp_path, monkeypatch, basis):
    lang = "simp_chinese" if basis else "english"
    root = tmp_path / "source"
    (root / lang).mkdir(parents=True)
    (root / f"Mod_l_{lang}.yml").write_text(f'l_{lang}:\n a:0 "Open the gate"\n')
    (root / lang / f"mod_l_{lang}.yml").write_text(f'l_{lang}:\n b:0 "Close the gate"\n')
    monkeypatch.setattr(core, "translate_batch", lambda *a, **kw: ["門の訳"])
    run = core.run_chinese_basis_translation if basis else core.run_translation
    out = tmp_path / "out"
    result = run(root, out, auto_qa=False)
    same = (out / "japanese/Mod_l_japanese.yml").samefile(out / "japanese/mod_l_japanese.yml")
    assert result.get("skipped", 0) == int(same)
    if same:
        assert set(core.parse_localization_file(out / "japanese/Mod_l_japanese.yml")[1]) == {"a"}
