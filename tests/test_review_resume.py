import pytest
import main
from test_differential_target_languages import differential_state


@pytest.mark.parametrize("mode", ["normal", "chinese"])
@pytest.mark.parametrize("stop", [True, False])
def test_incomplete_run_does_not_hide_changed_source(tmp_path, monkeypatch, mode, stop):
    core = main.core
    chinese = mode == "chinese"
    lang = "simp_chinese" if chinese else "english"
    run = core.run_chinese_basis_translation if chinese else core.run_translation
    root = tmp_path / "localization"
    root.mkdir()
    file = root / f"mod_l_{lang}.yml"
    out = tmp_path / "out"
    caches = tmp_path / "caches"
    cache = caches / "old" / core.CACHE_FILE_NAME
    new = caches / "new" / core.CACHE_FILE_NAME
    monkeypatch.setattr(main, "CACHE_ROOT", caches)
    def write(value):
        file.write_text(f'l_{lang}:\n a:0 "{value}"\n')
    write("开门" if chinese else "Open the gate")
    monkeypatch.setattr(core, "translate_batch", lambda *a, **kw: ["門を開く"])
    run(root, out, cache_path=cache, auto_qa=False)
    write("关闭大门" if chinese else "Close the gate")
    def interrupt(*a, **kw):
        raise core.StopRequested() if stop else RuntimeError("offline")
    monkeypatch.setattr(core, "translate_batch", interrupt)
    result = run(root, out, cache_path=cache, auto_qa=False)
    assert result["interrupted"] if stop else result["failed"] == 1
    item = dict(input=str(root), mod_root=str(tmp_path), cache=str(new),
                target_lang="japanese", output=str(out))
    state = differential_state(item)
    state._load_cache_registry = lambda: {str(root.resolve()): [{"cache": str(cache), "mode": mode}]}
    state._translation_status_missing_for_item = lambda *args: {"count": 0}
    new.parent.mkdir()
    diff = main.App._prepare_differential_cache(state, item, mode=mode)
    assert diff["counts"]["changed"] == 1
    monkeypatch.setattr(core, "translate_batch", lambda *a, **kw: ["門を閉じる"])
    assert run(root, out, cache_path=cache, auto_qa=False)["failed"] == 0
    assert main.App._prepare_differential_cache(state, item, mode=mode)["counts"]["changed"] == 0


@pytest.mark.parametrize("basis", [False, True])
def test_partial_output_then_revert_source_is_still_a_change(tmp_path, monkeypatch, basis):
    core = main.core
    lang = "simp_chinese" if basis else "english"
    run = core.run_chinese_basis_translation if basis else core.run_translation
    root = tmp_path / "source"
    root.mkdir()
    cache = tmp_path / "cache" / core.CACHE_FILE_NAME
    out = tmp_path / "out"
    def write(key, text):
        (root / f"{key}_l_{lang}.yml").write_text(f'l_{lang}:\n {key}:0 "{text}"\n')
    def fake(_, model, jobs, *args, **kw):
        if jobs[0]["value"] == "Stop here":
            raise core.StopRequested()
        return ["門を開く" if jobs[0]["value"] == "Open" else "門を閉じる"]
    monkeypatch.setattr(core, "translate_batch", fake)
    write("a", "Open")
    write("b", "Wait")
    run(root, out, cache_path=cache, auto_qa=False)
    write("a", "Close")
    write("b", "Stop here")
    assert run(root, out, cache_path=cache, auto_qa=False)["interrupted"]
    assert "門を閉じる" in (out / "japanese/a_l_japanese.yml").read_text()
    write("a", "Open")
    write("b", "Wait")
    diff = core.compare_source_manifests(core.load_source_manifest(cache), core.build_source_manifest(root))
    assert diff["counts"]["changed"] == 1
    assert diff["details"][0]["file"].startswith("a_l_")
