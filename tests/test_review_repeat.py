import pytest
import translator_core as core


@pytest.mark.parametrize("chinese", [False, True])
@pytest.mark.parametrize("value,reply,valid", [("EU", " ", "欧州"), ("From $A$ to $B$", "欠落", "@@1@@へ@@0@@から")])
def test_hold_same_invalid_cache_key_only_until_explicit_resume(tmp_path, monkeypatch, chinese, value, reply, valid):
    lang = "simp_chinese" if chinese else "english"
    src, out = tmp_path / "src", tmp_path / "out"
    src.mkdir()
    (out / "japanese").mkdir(parents=True)
    outputs = {}
    for n in range(30):
        (src / f"{n}_l_{lang}.yml").write_text(f'l_{lang}:\n k{n}:0 "{value}"\n')
        target = out / f"japanese/{n}_l_japanese.yml"
        target.write_text(f'l_japanese:\r\n k{n}:0 "手直し{n}"\r\n', encoding="utf-8-sig")
        outputs[target] = target.read_bytes()
    calls = []
    def translate(url, model, jobs, *args, **kwargs):
        calls.append([j["value"] for j in jobs])
        return [reply]
    monkeypatch.setattr(core, "translate_batch", translate)
    run = core.run_chinese_basis_translation if chinese else core.run_translation
    controller = core.TranslationController()
    first = run(src, out, controller=controller, auto_qa=True)
    assert calls == [[value]]
    assert first["failed"] == 30 and not core.load_cache(first["cache"])
    assert all(path.read_bytes() == old for path, old in outputs.items())
    reply = valid
    second = run(src, out, controller=controller, auto_qa=True)
    assert calls == [[value], [value]]
    assert second["failed"] == 0 and len(core.load_cache(second["cache"])) == 1
    assert all(path.read_bytes() != old for path, old in outputs.items())


def test_later_batch_not_sent_but_other_text_still_translated(tmp_path, monkeypatch):
    src = tmp_path / "s_l_english.yml"
    src.write_text('l_english:\n a:0 "EU"\n b:0 "EU"\n c:0 "UK"\n')
    calls = []
    def translate(url, model, jobs, *args, **kwargs):
        calls.append(jobs[0]["value"])
        return [" " if calls[-1] == "EU" else "英国"]
    monkeypatch.setattr(core, "translate_batch", translate)
    result = core.run_translation(src, tmp_path / "out", batch_size=1)
    assert calls == ["EU", "UK"]
    assert result["failed"] == 2
    assert list(core.load_cache(result["cache"]).values()) == ["英国"]


def test_hold_shared_across_queue_but_separate_by_settings(tmp_path, monkeypatch):
    from types import SimpleNamespace
    from queue import SimpleQueue
    import main
    calls = []
    def translate(url, model, jobs, *args, **kwargs):
        calls.append(kwargs["extra_rules"])
        return [" "]
    monkeypatch.setattr(core, "translate_batch", translate)
    items = []
    for i, rule in enumerate(["", "", "Use full names"]):
        src = tmp_path / f"{i}_l_english.yml"
        src.write_text('l_english:\n a:0 "EU"\n')
        items.append(dict(input=str(src), output=str(tmp_path / str(i)),
                          cache=str(tmp_path / str(i) / "cache.json"), extra_rules=rule))
    state = SimpleNamespace(queue_items=items, events=SimpleQueue(), controller=core.TranslationController(),
        translation_start_settings={"model":"m", "autoqa":True}, _checkpoint=lambda *a: None,
        _ensure_item_cache=lambda item: item["cache"], _register_cache_job=lambda item: None,
        _item_has_remaining_translation_gap=lambda item: False, _write_session_file=lambda **kw: None)
    main.App._queue_worker(state)
    assert calls == ["", "Use full names"]
    assert all(not main.App._queue_item_is_completed(state, item) for item in items)
