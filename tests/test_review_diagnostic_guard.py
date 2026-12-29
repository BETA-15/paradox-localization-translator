from pathlib import Path
from unittest.mock import patch
import pytest
import main
import translator_core as core


def loc(root, lang, text, name="s"):
    p = root / "localization" / lang / f"{name}_l_{lang}.yml"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(f'l_{lang}:\n{ text }\n', encoding="utf-8-sig")
    return p


@pytest.mark.parametrize("bad", [' b:0 "Broken', ' b:0 "Broken\\"', ' unknown row'])
@pytest.mark.parametrize("lang", ["english", "japanese"])
@pytest.mark.parametrize("kind", ["extra", "duplicate"])
def test_no_removals_if_any_definition_unreadable(tmp_path, bad, lang, kind):
    src = loc(tmp_path, "english", ' a:0 "Hello"')
    dst = loc(tmp_path, "japanese", ' b:0 "手直し"')
    if kind == "duplicate":
        loc(tmp_path, "japanese", ' b:0 "手直し"', "t")
    invalid = src if lang == "english" else dst
    with invalid.open("a") as f:
        f.write(bad)
    result = main.App._analyze_localization_health(None, tmp_path, {}, {})
    assert not result["remove_by_file"]
    assert not any(issue["kind"].startswith("不要") for issue in result["issues"])
    assert any(f"{invalid}:3" in issue["detail"] for issue in result["issues"])


@pytest.mark.parametrize("extra", ["", '\n c:0 "残す"'])
def test_apply_rechecks_before_unlink_or_rewrite(tmp_path, extra):
    target = loc(tmp_path, "japanese", ' a:0 "編集"\n b:0 "欠け' + extra)
    with patch.object(Path, "unlink") as delete, patch.object(Path, "write_bytes") as write:
        with pytest.raises(ValueError, match=r"yml:3"):
            main.App._apply_localization_removal_plan(None, {str(target): {"a"}})
        delete.assert_not_called()
        write.assert_not_called()


@pytest.mark.parametrize("op", ["read", "update", "upsert"])
def test_unreadable_row_cannot_be_silently_dropped(tmp_path, op):
    f = loc(tmp_path, "japanese", ' a:0 "手直し"\n b:0 "欠け')
    old = f.read_bytes()
    with pytest.raises(ValueError, match=r"yml:3"):
        if op == "read":
            core.parse_localization_file(f)
        elif op == "update":
            core.update_localization_value(f, "a", "変更")
        else:
            core.upsert_localization_values(f, {"a": "変更"})
    assert old == f.read_bytes()


@pytest.mark.parametrize("failed", [False, True])
@pytest.mark.parametrize("bad_source", [False, True])
def test_qa_rollback_cannot_delete_on_parse_failure(tmp_path, monkeypatch, failed, bad_source):
    src = loc(tmp_path, "english", ' a:0 "Hello"')
    dst = tmp_path / "out_l_japanese.yml"
    def mid_repair(*args, **kwargs):
        (src if bad_source else dst).write_text('l_english:\n a:0 "Oops')
        if failed:
            raise RuntimeError("failure")
        return {"initial_errors": 1, "final_errors": 1}
    monkeypatch.setattr(core, "qa_file_with_auto_repair", mid_repair)
    result = core.auto_repair_qa_pairs([{"source": src, "target": dst}], backup_root=tmp_path/"backup",
        model="m", provider="Ollama", api_key="", url="", preset="General")
    assert dst.exists() and result["summary"]["failed_files"] == 1


@pytest.mark.parametrize("side", ["source", "loser", "winner", "output"])
@pytest.mark.parametrize("rewrite", [False, True])
def test_recheck_whole_integration_after_backup(tmp_path, monkeypatch, side, rewrite):
    from types import SimpleNamespace
    from queue import Queue
    from unittest.mock import Mock

    a, b = tmp_path/"source", tmp_path/"translation"
    src = loc(a, "english", ' k:0 "Bank"')
    loser = loc(a, "japanese", ' k:0 "訳"')
    winner = loc(b, "japanese", ' k:0 "手直し"' if rewrite else ' other:0 "訳"')
    output = loc(b, "japanese", ' old:0 "手直し"', "zzz_paradox_localization_translator_consolidated")
    bad = dict(source=src, loser=loser, winner=winner, output=output)[side]
    pair = dict(source_root=str(a), translation_root=str(b), target="translation",
                source_vals={"k": [{"file": str(loser), "value": "訳"}]},
                translation_vals={"k": [{"file": str(winner), "value": "手直し"}]} if rewrite else {})
    state = Mock(diagnostic_thread=None, diagnostic_generation=0, events=Queue(),
                 diagnostic_conflict_choices={"id": "source"})
    state.target_lang_var.get.return_value = "japanese"
    state._selected_diagnostic_roots.return_value = [a]
    state._all_known_mod_roots_for_diagnostic.return_value = [a, b]
    state._diagnostic_source_key_index.return_value = {}, {}
    state._diagnostic_allowed_context.return_value = {}
    state._diagnostic_conflict_id.return_value = "id"
    state._analyze_localization_health.return_value = {}
    state._build_diagnostic_integrations.return_value = [pair]
    state._apply_localization_removal_plan = main.App._apply_localization_removal_plan.__get__(state)
    def backup(*args):
        bad.write_text('l_japanese:\n k:0 "欠け')
    state._backup_localization_for_repair.side_effect = backup
    monkeypatch.setattr(main.threading, "Thread", lambda target, **kw: SimpleNamespace(start=target))
    monkeypatch.setattr(main.messagebox, "askyesno", lambda *args: True)
    with patch.object(Path, "unlink") as unlink, patch.object(Path, "write_bytes") as write, \
            patch.object(core, "upsert_localization_values", return_value=1) as upsert:
        main.App._start_localization_diagnostic(state, repair=True)
        assert state._backup_localization_for_repair.called
        unlink.assert_not_called()
        write.assert_not_called()
        upsert.assert_not_called()
        assert any(kind == "diagnostic_error" and f"{bad}:2" in data["error"] for kind, data in state.events.queue)


def test_linked_source_read_error_blocks_removal_in_translation_mod(tmp_path):
    source = tmp_path / "base"
    target = tmp_path / "companion"
    bad = loc(source, "english", ' b:0 "No close')
    loc(target, "japanese", ' b:0 "手直し"')
    index, meta = main.App._diagnostic_source_key_index(None, [source, target])
    relations = {str(target.resolve()): [{"classification": "auto", "source_path": str(source.resolve())}]}
    context = main.App._diagnostic_allowed_context(None, [source, target], meta, relations)
    result = main.App._analyze_localization_health(None, target, index, meta, allowed_context=context)
    assert not result["remove_by_file"]
    assert str(bad) in result["read_errors"]


def test_preserve_empty_reserved_file_when_plan_is_stale(tmp_path):
    reserved = loc(tmp_path, "japanese", ' # b:0 "reserve')
    with patch.object(Path, "unlink") as delete, patch.object(Path, "write_bytes") as write:
        main.App._apply_localization_removal_plan(None, {str(reserved): {"old"}})
        delete.assert_not_called()
        write.assert_not_called()
