from queue import Queue
from types import SimpleNamespace

import pytest
import main

core = main.core


@pytest.mark.parametrize("chinese,repair", [(False, False), (False, True), (True, False)])
@pytest.mark.parametrize("line_no", [2, 4])
def test_mixed_source_protects_old_file_and_reports_physical_line(tmp_path, monkeypatch, chinese, repair, line_no):
    lang = "simp_chinese" if chinese else "english"
    root = tmp_path / "mod/localization"
    src = root / lang / f"s_l_{lang}.yml"
    mod = root / "japanese/s_l_japanese.yml"
    out = tmp_path / "out"
    target = out / "japanese/s_l_japanese.yml"
    for path in (src, mod, target):
        path.parent.mkdir(parents=True)
    lines = [f"l_{lang}:", ' a:0 "North"', '  # reserved:0 "']
    lines.insert(line_no - 1, ' b:0 "South')
    src.write_text("\r\n".join(lines) + "\r\n", encoding="utf-8-sig")
    target.write_text('l_japanese:\r\n a:0 "旧訳"\r\n b:0 "手直し済"\r\n', encoding="utf-8-sig")
    mod.write_text('l_japanese:\r\n a:0 "配布用"\r\n b:0 "南"\r\n', encoding="utf-8-sig")
    before = target.read_bytes(), mod.read_bytes()
    events, calls = [], []
    def translate(*a, **kw):
        calls.append(1)
        return ["北"]
    monkeypatch.setattr(core, "translate_batch", translate)
    run = core.run_chinese_basis_translation if chinese else core.run_translation
    result = run(root, out, controller=core.TranslationController(progress_callback=events.append),
                 auto_qa=True, **({} if chinese else {"include_target_files": repair}))
    assert (target.read_bytes(), mod.read_bytes()) == before
    assert not calls and result["skipped"] == 1
    error, = [e for e in events if e["kind"] == "file_error"]
    assert error["file"] == str(src) and str(line_no) in error["message"]
    messages = []
    state = SimpleNamespace(events=Queue(), _append_log=messages.append, _append_chinese_log=messages.append,
                            _refresh_operation_states=lambda: None, _poll_events=lambda: None, after=lambda *a: None)
    state.events.put(("chinese_progress" if chinese else "progress", error))
    main.App._poll_events(state)
    assert src.name in messages[0] and str(line_no) in messages[0]


def test_comments_reserved_values_and_partial_gap_are_not_damage(tmp_path, monkeypatch):
    src = tmp_path / "s_l_english.yml"
    src.write_text('l_english:\n # b:0 "unfinished\n reserve:0 ""\n a:0 "North" # "note\n')
    monkeypatch.setattr(core, "translate_batch", lambda *a, **kw: ["北"])
    result = core.run_translation(src, tmp_path / "out", auto_qa=False)
    assert not result["skipped"]
    assert core.parse_localization_file(tmp_path / "out/japanese/s_l_japanese.yml")[1] == {"a": "北", "reserve": ""}
    assert main.App._queue_item_is_completed(None, {"status": main.status_value("done_partial_gap")})


def test_legacy_snapshot_cannot_hide_broken_key(tmp_path):
    from test_differential_target_languages import differential_state
    src = tmp_path / "source"
    src.mkdir()
    (src / "s_l_english.yml").write_text('l_english:\n a:0 "North"\n b:0 "South\n')
    old = tmp_path / "old" / core.CACHE_FILE_NAME
    old.parent.mkdir()
    core.save_cache(old, {})
    snapshot = core.build_source_manifest(src)
    for entry in snapshot["files"].values():
        entry.pop("invalid_rows", None)
    core.save_source_manifest(old, snapshot)
    item = dict(input=str(src), output=str(tmp_path / "out"), target_lang="japanese",
                cache=str(tmp_path / "new" / core.CACHE_FILE_NAME), status=main.status_value("done_partial_gap"))
    state = differential_state(item)
    state._find_previous_cache = lambda *a, **kw: old
    state._translation_status_missing_for_item = lambda *a: {"count": 0}
    assert main.App._prepare_differential_cache(state, item) is None
    assert not main.App._queue_item_is_completed(state, item)


@pytest.mark.parametrize("operation", ["source", "full", "gap", "missing"])
def test_stale_completed_output_cannot_write_broken_keys(tmp_path, monkeypatch, operation):
    from pathlib import Path
    from test_overwrite_languages import setup, write
    app, item, existing = setup(tmp_path, monkeypatch, "japanese")
    item["status"] = main.status_value("done_partial_gap")
    if operation == "source":
        existing = Path(item["mod_root"]) / "localization/japanese/source_l_japanese.yml"
        write(existing, "japanese", {"kept": "手直し"})
    output = Path(item["output"]) / "japanese/source_l_japanese.yml"
    output.write_text('l_japanese:\n kept:0 "新しい訳"\n added:0 "未完\n')
    before = existing.read_bytes()
    if operation == "source":
        ok, reason = main.App._perform_source_mod_overwrite(app, item, False, False)
    elif operation == "full":
        conflict = dict(path=item["external_translation_path"], localization=item["external_translation_localization"])
        ok, reason = main.App._perform_full_translation_mod_overwrite(app, item, conflict, False, False)
    elif operation == "gap":
        ok, reason = main.App._perform_external_gap_overwrite(app, item, False, False)
    else:
        ok, reason = main.App._merge_missing_only_output(app, item, existing.parents[1], existing.parents[2], False, False)
    assert not ok and output.name in reason and ":3" in reason
    assert existing.read_bytes() == before
    assert not main.App._queue_item_is_completed(app, item)
