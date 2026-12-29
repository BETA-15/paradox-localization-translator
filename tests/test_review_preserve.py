import pytest
import translator_core as core


@pytest.mark.parametrize("basis", [False, True])
@pytest.mark.parametrize("auto_qa", [False, True])
def test_existing_translation_survives_failed_rerun(tmp_path, monkeypatch, basis, auto_qa):
    lang = "simp_chinese" if basis else "english"
    values = ("打开大门", "关闭大门") if basis else ("Open the gate", "Close the gate")
    source = tmp_path / f"mod_l_{lang}.yml"
    source.write_text(f'l_{lang}:\n a:0 "{values[0]}"\n b:0 "{values[1]}"\n')
    out = tmp_path / "out"
    target = out / "japanese/mod_l_japanese.yml"
    target.parent.mkdir(parents=True)
    old = 'l_japanese:\n a:0 "手直しした訳"\n b:0 "門を閉じる"\n'.encode("utf-8-sig")
    target.write_bytes(old)
    calls = []
    def translate(url, model, jobs, *args, **kwargs):
        calls.append(jobs[0]["key"])
        if calls == ["a", "b"]:
            raise RuntimeError("offline")
        return ["門を開く" if calls[-1] == "a" else "門を閉じる"]
    monkeypatch.setattr(core, "translate_batch", translate)
    run = core.run_chinese_basis_translation if basis else core.run_translation
    result = run(source, out, batch_size=1, auto_qa=auto_qa)
    assert result["failed"] == 1
    assert "手直しした訳" in target.read_text(encoding="utf-8-sig")
    assert target.read_bytes() == old
    assert calls == ["a", "b"]
    assert run(source, out, batch_size=1, auto_qa=False)["failed"] == 0
    assert calls == ["a", "b", "b"]
    assert core.parse_localization_file(target)[1]["a"] == "門を開く"


@pytest.mark.parametrize("basis", [False, True])
def test_preserved_output_is_explained_in_progress_log(tmp_path, monkeypatch, basis):
    from queue import Queue
    from types import SimpleNamespace
    import main

    lang = "simp_chinese" if basis else "english"
    source = tmp_path / f"mod_l_{lang}.yml"
    source.write_text(f'l_{lang}:\n a:0 "Open the gate"\n b:0 "Close the gate"\n')
    out = tmp_path / "out"
    target = out / "japanese/mod_l_japanese.yml"
    target.parent.mkdir(parents=True)
    target.write_bytes(b"old")
    def translate(url, model, jobs, *args, **kwargs):
        if jobs[0]["key"] == "b":
            raise RuntimeError("offline")
        return ["門を開く"]
    monkeypatch.setattr(core, "translate_batch", translate)
    events = []
    run = core.run_chinese_basis_translation if basis else core.run_translation
    run(source, out, batch_size=1, auto_qa=False,
        controller=core.TranslationController(progress_callback=events.append))
    messages = []
    state = SimpleNamespace(events=Queue(), progress={}, _append_log=messages.append,
        _append_chinese_log=messages.append, _refresh_operation_states=lambda: None,
        _poll_events=lambda: None, after=lambda *a: None)
    state.events.put(("chinese_progress" if basis else "progress", events[-1]))
    main.App._poll_events(state)
    assert target.read_bytes() == b"old"
    assert messages == [core.i18n.t("u9.output_preserved", path=str(target), saved=1, failed=1)]
    for lang in core.i18n.UI_LANGUAGES:
        message = core.i18n.strings(lang)["u9.output_preserved"]
        assert all("{" + key + "}" in message for key in ("path", "saved", "failed"))
