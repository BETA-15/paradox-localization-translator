import errno
import os
from pathlib import Path
import pytest
import main
import translator_core as c

OLD = 'l_japanese:\r\n a:0 "手直し"\r\n b:0 "乙"\r\n'.encode("utf-8-sig")
NEW = OLD.replace("手直し".encode(), "新訳".encode())


@pytest.fixture
def target(tmp_path, monkeypatch):
    monkeypatch.setattr(main, "BACKUP_ROOT", tmp_path / "backups")
    path = tmp_path / "my-mod/localization/japanese/mod_l_japanese.yml"
    path.parent.mkdir(parents=True)
    path.write_bytes(OLD)
    return path


def records():
    return list(c.file_backups())


def test_round_trip_and_noop(target):
    before = target.stat().st_ino
    c._replace_translation(target, text=OLD.decode())
    assert target.stat().st_ino == before
    assert not records()
    c._replace_translation(target, text=NEW.decode())
    row, = records()
    assert row["count"] == 1 and row["size"] >= len(OLD)
    assert row["mod"] == "my-mod" and row["created_at"]
    changes = c.file_changes(row)
    assert "手直し" in changes and "新訳" in changes and "乙" not in changes
    c.restore_file_backup(row)
    assert target.read_bytes() == OLD
    redo, = [r for r in records() if r != row]
    c.restore_file_backup(redo)
    assert target.read_bytes() == NEW
    assert len(records()) == 3
    c.delete_file_backup(redo)
    assert len(records()) == 2 and target.read_bytes() == NEW


@pytest.mark.parametrize("code", [errno.ENOSPC, errno.EACCES])
@pytest.mark.parametrize("route", ["output", "copy", "patch", "upsert", "diagnose", "delete", "discard", "exact", "legacy"])
def test_backup_failure_is_a_veto(target, monkeypatch, tmp_path, route, code):
    src = tmp_path / "stage/japanese" / target.name
    src.parent.mkdir(parents=True)
    src.write_bytes(NEW)
    def refuse(*args, **kwargs):
        raise OSError(code, os.strerror(code))
    monkeypatch.setattr(c, "_backup_qa_repair_target", refuse)
    def snapshot(exact):
        main._restore_snapshot(src.parent.parent, target.parents[2], target.parents[1], exact, tmp_path)
    actions = {
        "output": lambda: c._replace_translation(target, text=NEW.decode()),
        "copy": lambda: main._copy_target_output(src, target, "japanese", set()),
        "patch": lambda: c.update_localization_value(target, "a", "上書き"),
        "upsert": lambda: c.upsert_localization_values(target, {"new": "追加"}),
        "diagnose": lambda: main.App._apply_localization_removal_plan(None, {str(target): {"a"}}),
        "delete": lambda: main.App._apply_localization_removal_plan(None, {str(target): {"a","b"}}),
        "discard": lambda: c._discard_new_qa_output(src, target),
        "exact": lambda: snapshot(True),
        "legacy": lambda: snapshot(False),
    }
    with pytest.raises(OSError) as ex:
        actions[route]()
    assert ex.value.errno == code
    assert target.read_bytes() == OLD


@pytest.mark.parametrize("codec", ["utf-16-le", "utf-16-be", "utf-8-sig"])
def test_restore_deleted_and_rewritten(target, codec):
    original = ('\ufeff' if codec.startswith("utf-16") else '') + OLD.decode("utf-8-sig")
    raw = original.encode(codec)
    target.write_bytes(raw)
    main.App._apply_localization_removal_plan(None, {str(target): {"a"}})
    main.App._apply_localization_removal_plan(None, {str(target): {"b"}})
    assert not target.exists()
    assert len(records()) == 2
    row, = [r for r in records() if "手直し" in c.file_changes(r)]
    c.restore_file_backup(row)
    assert target.read_bytes() == raw


def test_bad_backup_never_overwrites(target, monkeypatch):
    c._replace_translation(target, text=NEW.decode())
    row, = records()
    saved = Path(row["backup"])
    saved.write_bytes(b"invalid")
    with pytest.raises(ValueError):
        c.restore_file_backup(row)
    assert target.read_bytes() == NEW


def test_failed_replace_is_not_shown_as_a_completed_change(target, monkeypatch):
    original = Path.replace
    def fail(path, dest):
        if dest == target:
            raise PermissionError()
        return original(path, dest)
    monkeypatch.setattr(Path, "replace", fail)
    with pytest.raises(PermissionError):
        c._replace_translation(target, text=NEW.decode())
    assert target.read_bytes() == OLD
    row, = records()
    assert row["pending"]


def test_approval_and_restoration_fail_closed(target, monkeypatch, tmp_path):
    src = target.parents[1]/"english/mod_l_english.yml"
    src.parent.mkdir()
    src.write_text('l_english:\n a:0 "Call "Bank"\n b:0 "Other"\n')
    monkeypatch.setattr(c, "translate_batch", lambda url, model, jobs, *a, **kw: ["新訳"]*len(jobs))
    c.run_translation(src,target.parents[1],auto_qa=False,cache_path=tmp_path/"cache.json")
    doc=c.read_review(target)
    assert not doc["blocked"] and len(doc["rows"]) == 1
    def fail(*args):
        raise PermissionError()
    with monkeypatch.context() as ctx:
        ctx.setattr(c,"_backup_qa_repair_target",fail)
        with pytest.raises(PermissionError):
            c.accept_review(target,doc,"a",source=src)
        assert c.read_review(target)==doc and target.read_bytes()==OLD
    c.accept_review(target,doc,"a",source=src)
    updated=target.read_bytes()
    assert sum(r["incomplete"] for r in records()) == 1
    row, = [r for r in records() if not r["incomplete"]]
    assert updated!=OLD
    monkeypatch.setattr(c,"_backup_qa_repair_target",fail)
    with pytest.raises(PermissionError):
        c.restore_file_backup(row)
    assert target.read_bytes()==updated


def test_failed_manifest_never_allows_replace(target,monkeypatch):
    orig=c.save_json
    def fail(path,data):
        if data.get("kind")=="translation_file":
            raise PermissionError()
        orig(path,data)
    monkeypatch.setattr(c,"save_json",fail)
    with pytest.raises(PermissionError):
        c._replace_translation(target, payload=NEW)
    assert target.read_bytes()==OLD


def test_file_list_and_selected_actions(target,monkeypatch):
    from unittest.mock import Mock
    import queue
    from types import SimpleNamespace as NS
    c._replace_translation(target, payload=NEW)
    app=Mock(backup_restore_operation_thread=None,events=queue.Queue())
    app._active_file_operation_names.return_value=[]
    app._backup_manifest_records.return_value=[]
    app._backup_game_name_for_root.return_value="Test"
    app._safe_backup_mod_token.side_effect=str
    row,=main.App._collect_backup_restore_entries_background(app)
    assert row["file_record"] and row["target_root"]==target and row["count"]==1
    assert "1" in row["state"] and row["format"].endswith(" B")
    app.backup_restore_entry_map={"a":row}
    app.backup_restore_tree.selection.return_value=["a"]
    monkeypatch.setattr(main.threading,"Thread",lambda target,**kw:NS(start=target))
    monkeypatch.setattr(main.messagebox,"askyesno",Mock(side_effect=[False,False,True,True]))
    for action in ["delete","restore"]:
        main.App._selected_file_action(app,action)
        assert target.read_bytes()==NEW and len(records())==1
    main.App._selected_file_action(app,"restore")
    assert app.events.get_nowait()[0]=="file_restore_done"
    assert target.read_bytes()==OLD and len(records())==2
    main.App._selected_file_action(app,"delete")
    assert target.read_bytes()==OLD and len(records())==1


@pytest.mark.parametrize("blocked", [True, False])
def test_migration_of_newer_output_is_reversible(target, tmp_path, monkeypatch, blocked):
    origin = tmp_path / "legacy" / target.name
    origin.parent.mkdir()
    origin.write_bytes(NEW)
    os.utime(target, (1, 1))
    monkeypatch.setattr(main, "OUTPUT_ROOT", target.parent)
    if blocked:
        def refuse(*args, **kw):
            raise OSError(errno.ENOSPC, "disk full")
        monkeypatch.setattr(c, "_backup_qa_repair_target", refuse)
    copied = main._merge_legacy_tree(origin.parent, target.parent)
    assert copied == int(not blocked)
    if not blocked:
        assert target.read_bytes() == NEW
        row, = records()
        c.restore_file_backup(row)
    assert target.read_bytes() == OLD and origin.read_bytes() == NEW


def test_unfinished_copies_are_visible_counted_and_removable(target, monkeypatch):
    from unittest.mock import Mock
    def full(*args, **kwargs):
        raise OSError(errno.ENOSPC, "full")
    with monkeypatch.context() as m:
        m.setattr(Path, "write_text", full)
        for _ in range(10):
            with pytest.raises(OSError):
                c._replace_translation(target, payload=NEW)
    rows = records()
    assert len(rows) == 10
    assert sum(r["size"] for r in rows) == sum(
        f.stat().st_size for f in c._history_root().rglob("*") if f.is_file())
    assert all(r["incomplete"] for r in rows)
    app = Mock()
    app._backup_manifest_records.return_value = []
    app._safe_backup_mod_token.side_effect = str
    entries = main.App._collect_backup_restore_entries_background(app)
    assert len(entries) == 10 and all("未完了" in row["kind"] for row in entries)
    app.backup_restore_tree.selection.return_value = ["one"]
    app.backup_restore_entry_map = {"one": entries[0]}
    main.App._on_backup_restore_selected(app)
    app.backup_restore_btn.config.assert_called_with(state="disabled")
    with pytest.raises(ValueError):
        c.restore_file_backup(entries[0])
    c.delete_file_backup(entries[0])
    assert len(records()) == 9 and target.read_bytes() == OLD


def test_hidden_files_in_selected_backup_are_removed(target):
    c._replace_translation(target, payload=NEW)
    row, = records()
    for folder in (row["entry_root"], row["backup"].parent):
        (folder / ".DS_Store").write_bytes(b"hidden")
    c._replace_translation(target, payload=OLD)
    c.delete_file_backup(row)
    other, = records()
    assert other["backup"].read_bytes() == NEW
    assert not row["entry_root"].exists() and target.read_bytes() == OLD


def test_unknown_files_and_links_prevent_partial_delete(target, tmp_path):
    c._replace_translation(target, payload=NEW)
    row, = records()
    unexpected = row["backup"].parent / "other.txt"
    unexpected.write_text("private")
    with pytest.raises((ValueError, OSError)):
        c.delete_file_backup(row)
    assert row["backup"].read_bytes() == OLD and unexpected.read_text() == "private"
    unexpected.rename(tmp_path/"private")
    (row["backup"].parent / ".alias").symlink_to(tmp_path, target_is_directory=True)
    with pytest.raises((ValueError, OSError)):
        c.delete_file_backup(row)
    assert row["backup"].read_bytes() == OLD and (tmp_path/"private").read_text() == "private"


def test_partial_delete_reports_remaining_and_allows_retry(target, monkeypatch):
    c._replace_translation(target, payload=NEW)
    row, = records()
    unlink = Path.unlink
    def deny(path, *args, **kw):
        if path.name == "manifest.json":
            raise PermissionError("denied")
        return unlink(path, *args, **kw)
    with monkeypatch.context() as m:
        m.setattr(Path, "unlink", deny)
        with pytest.raises(OSError) as exc:
            c.delete_file_backup(row)
    assert "manifest.json" in str(exc.value) and str(row["entry_root"]) in str(exc.value)
    residue, = records()
    assert residue["incomplete"]
    c.delete_file_backup(residue)
    assert not records() and target.read_bytes() == NEW


def test_incomplete_entry_cannot_remove_later_completed_copy(target):
    c._replace_translation(target, payload=NEW)
    complete, = records()
    # Simulate listing a copy before its final manifest becomes visible.
    manifest = complete["entry_root"] / "manifest.json"
    saved = manifest.with_name("manifest.json.stub.tmp")
    manifest.rename(saved)
    incomplete, = records()
    assert incomplete["incomplete"]
    saved.rename(manifest)
    with pytest.raises(ValueError):
        c.delete_file_backup(incomplete)
    c.restore_file_backup(complete)
    assert target.read_bytes() == OLD


def test_ui_refreshes_and_reports_a_partial_delete(target, monkeypatch):
    from unittest.mock import Mock
    c._replace_translation(target, payload=NEW)
    row, = records()
    row.update(file_record=True, state="changed")
    app = Mock(backup_restore_entry_map={"one": row})
    app.backup_restore_tree.selection.return_value = ["one"]
    app._active_file_operation_names.return_value = []
    error = Mock()
    monkeypatch.setattr(main.messagebox, "askyesno", lambda *a, **kw: True)
    monkeypatch.setattr(main.messagebox, "showerror", error)
    monkeypatch.setattr(Path, "rmdir", Mock(side_effect=PermissionError("denied")))
    main.App._selected_file_action(app, "delete")
    app._refresh_backup_restore_entries.assert_called_once()
    detail = error.call_args.args[1]
    assert str(row["entry_root"]) in detail and "files" in detail and "残った" in detail
    assert records()[0]["incomplete"]


def test_readonly_snapshot(target):
    target.chmod(0o444)
    original = target.stat()
    folder = c._save_before_change(target, OLD, NEW)
    saved = folder / "files" / target.name
    for path in (saved, target):
        assert path.read_bytes() == OLD
        assert path.stat().st_mode == original.st_mode
        assert path.stat().st_mtime_ns == original.st_mtime_ns


def test_localized_error_log(monkeypatch):
    from unittest.mock import Mock
    import i18n
    record = Mock()
    monkeypatch.setattr(main, "record_error", record)
    app = Mock()
    for lang in i18n.UI_LANGUAGES:
        for key in ("u1.auto_qa_result", "u1.processing_result", "u9.qa_repair_summary", "u9.chinese_qa_summary"):
            for errors in (0, 1, 10):
                text = i18n.t_lang(lang, key, error_count=errors, warning_count=2,
                                   notice_count=3, repaired_count=4, repair_attempts=5,
                                   errors=errors, warnings=2, notices=3, repaired=4,
                                   mod="Error", failed=errors, jobs=2, processed=1, skipped=0)
                record.reset_mock()
                main.App._append_log(app, text.strip())
                assert record.call_count == bool(errors), text
        for text in (i18n.t_lang(lang, "p0.file_error", name="a", stage="b",
                                 error_type="Value", action="c"), "Exception: bad input"):
            record.reset_mock()
            main.App._append_log(app, main._LogMessage(text, is_error=True))
            record.assert_called_once()
