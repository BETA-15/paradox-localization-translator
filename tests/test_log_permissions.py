"""R0960 続き (5): 新規ログ・診断ZIPを 0600 で作成し、既存ファイルの権限は変えない試験。"""
from __future__ import annotations

import os
import stat
import sys
import zipfile
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[1]
APP_DIR = ROOT / "app"
if str(APP_DIR) not in sys.path:
    sys.path.insert(0, str(APP_DIR))

import main  # noqa: E402


class _FakeVar:
    def __init__(self, value=""):
        self._value = value

    def get(self):
        return self._value

    def set(self, value):
        self._value = value


class _FixedDateTime(datetime):
    @classmethod
    def now(cls, tz=None):
        return cls(2026, 11, 30, 22, 45, 0, tzinfo=tz)


def _isolate_perm_paths(tmp_path: Path, monkeypatch):
    app_home = tmp_path / "設定"
    cache_root = tmp_path / "キャッシュ"
    backup_root = tmp_path / "バックアップ"
    log_root = tmp_path / "ログ"
    error_root = log_root / "エラー"
    diag_root = log_root / "診断"
    system_root = log_root / "システム"
    judgement_root = log_root / "判定"
    for d in (app_home, cache_root, backup_root, error_root, diag_root, system_root, judgement_root):
        d.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(main, "DATA_ROOT", tmp_path)
    monkeypatch.setattr(main, "APP_HOME", app_home)
    monkeypatch.setattr(main, "CACHE_ROOT", cache_root)
    monkeypatch.setattr(main, "BACKUP_ROOT", backup_root)
    monkeypatch.setattr(main, "LOG_ROOT", log_root)
    monkeypatch.setattr(main, "ERROR_LOG_ROOT", error_root)
    monkeypatch.setattr(main, "DIAGNOSTIC_LOG_ROOT", diag_root)
    monkeypatch.setattr(main, "SYSTEM_LOG_ROOT", system_root)
    monkeypatch.setattr(main, "JUDGEMENT_LOG_ROOT", judgement_root)
    monkeypatch.setattr(main, "SESSION_PATH", app_home / "session.json")
    monkeypatch.setattr(main, "RESUME_STATE_PATH", app_home / "resume_state.json")
    monkeypatch.setattr(main, "RESUME_HISTORY_PATH", system_root / "resume_history.jsonl")
    monkeypatch.setattr(main, "datetime", _FixedDateTime)
    return {
        "error_root": error_root,
        "diag_root": diag_root,
        "system_root": system_root,
        "judgement_root": judgement_root,
        "resume_history": system_root / "resume_history.jsonl",
    }


def _run_startup_fatal_log_open(monkeypatch):
    monkeypatch.setattr(main, "_collect_native_crash_reports", lambda: None)
    monkeypatch.setattr(main, "_mark_runtime_started", lambda: None)
    monkeypatch.setattr(main, "_scrub_persisted_session_secrets", lambda: 0)
    monkeypatch.setattr(main.faulthandler, "enable", lambda **_kw: None)
    monkeypatch.setattr(main.BaseTk, "__init__", lambda self: None)

    class _StopInit(Exception):
        pass

    class _DummyApp(main.App):
        def title(self, *_a, **_kw):
            raise _StopInit()

    dummy = _DummyApp.__new__(_DummyApp)
    try:
        main.App.__init__(dummy)
    except _StopInit:
        pass
    finally:
        handle = getattr(dummy, "_fatal_log_handle", None)
        if handle is not None:
            handle.close()


@pytest.mark.skipif(os.name != "posix", reason="POSIX file permissions only")
def test_new_logs_and_diagnostic_zip_are_created_0600_under_umask_022(tmp_path, monkeypatch):
    """umask 022 の下でも新規作成されるエラーログ・fatalログ・再開履歴・診断ZIPは 0600 になる。"""
    paths = _isolate_perm_paths(tmp_path, monkeypatch)
    os.chmod(paths["error_root"], 0o755)
    os.chmod(paths["diag_root"], 0o755)

    notices = []
    errors = []
    monkeypatch.setattr(main.messagebox, "showinfo", lambda _t, msg: notices.append(msg))
    monkeypatch.setattr(main.messagebox, "showerror", lambda _t, msg: errors.append(msg))

    old_umask = os.umask(0o022)
    try:
        # 1. record_error による新規エラーログ
        main.record_error("perm test", detail="new error log entry")
        error_log = paths["error_root"] / "errors_20261130.log"
        assert error_log.exists()
        assert stat.S_IMODE(error_log.stat().st_mode) == 0o600

        # 2. App.__init__ による新規 fatal ログ
        _run_startup_fatal_log_open(monkeypatch)
        fatal_log = paths["error_root"] / "fatal_20261130.log"
        assert fatal_log.exists()
        assert stat.S_IMODE(fatal_log.stat().st_mode) == 0o600

        # 3. _append_resume_history による新規再開履歴ログ
        main.App._append_resume_history(
            SimpleNamespace(),
            "state_saved",
            {"active": False, "restore_on_launch": False, "queue_index": 0, "queue": []},
        )
        assert paths["resume_history"].exists()
        assert stat.S_IMODE(paths["resume_history"].stat().st_mode) == 0o600

        # 4. collect_error_logs による新規診断 ZIP
        state = SimpleNamespace(
            ui_language="japanese",
            provider_var=_FakeVar("OpenAI"),
            model_var=_FakeVar("model-x"),
            monitor_provider_var=_FakeVar("Ollama"),
            monitor_model_var=_FakeVar(""),
        )
        main.App.collect_error_logs(state)
        assert errors == []
        assert notices
        diag_zip = paths["diag_root"] / "ParadoxLocalizationTranslator_diagnostics_20261130_224500.zip"
        assert diag_zip.exists()
        assert stat.S_IMODE(diag_zip.stat().st_mode) == 0o600
        with zipfile.ZipFile(diag_zip, "r") as zf:
            assert "diagnostics.json" in zf.namelist()
            assert "logs/エラー/errors_20261130.log" in zf.namelist()

        # 5. ログ・ZIP フォルダの権限は変更していないこと
        assert stat.S_IMODE(paths["error_root"].stat().st_mode) == 0o755
        assert stat.S_IMODE(paths["diag_root"].stat().st_mode) == 0o755
    finally:
        os.umask(old_umask)


@pytest.mark.skipif(os.name != "posix", reason="POSIX file permissions only")
def test_appending_to_existing_logs_preserves_existing_permissions(tmp_path, monkeypatch):
    """既存ログファイルへの追記では元の権限（0644・0640）を変えない。"""
    paths = _isolate_perm_paths(tmp_path, monkeypatch)

    error_log = paths["error_root"] / "errors_20261130.log"
    error_log.write_text("existing error\n", encoding="utf-8")
    os.chmod(error_log, 0o644)

    fatal_log = paths["error_root"] / "fatal_20261130.log"
    fatal_log.write_text("existing fatal\n", encoding="utf-8")
    os.chmod(fatal_log, 0o640)

    resume_history = paths["resume_history"]
    resume_history.write_text('{"event":"old"}\n', encoding="utf-8")
    os.chmod(resume_history, 0o644)

    old_umask = os.umask(0o022)
    try:
        main.record_error("append test", detail="second entry")
        _run_startup_fatal_log_open(monkeypatch)
        main.App._append_resume_history(
            SimpleNamespace(),
            "state_saved",
            {"active": False, "restore_on_launch": False, "queue_index": 0, "queue": []},
        )
    finally:
        os.umask(old_umask)

    assert "second entry" in error_log.read_text(encoding="utf-8")
    assert stat.S_IMODE(error_log.stat().st_mode) == 0o644
    assert stat.S_IMODE(fatal_log.stat().st_mode) == 0o640
    assert "state_saved" in resume_history.read_text(encoding="utf-8")
    assert stat.S_IMODE(resume_history.stat().st_mode) == 0o644


def test_non_posix_platform_uses_standard_open_without_posix_chmod(tmp_path, monkeypatch):
    """Windows 等（os.name != 'posix'）では POSIX 権限処理を行わず従来どおり動く。"""
    paths = _isolate_perm_paths(tmp_path, monkeypatch)
    notices = []
    errors = []
    monkeypatch.setattr(main.messagebox, "showinfo", lambda _t, msg: notices.append(msg))
    monkeypatch.setattr(main.messagebox, "showerror", lambda _t, msg: errors.append(msg))
    monkeypatch.setattr(main, "_use_posix_private_mode", lambda: False)

    os_open_calls = []
    orig_os_open = os.open
    monkeypatch.setattr(main.os, "open", lambda *a, **kw: (os_open_calls.append(a), orig_os_open(*a, **kw))[1])

    main.record_error("win test", detail="win entry")
    error_log = paths["error_root"] / "errors_20261130.log"
    assert "win entry" in error_log.read_text(encoding="utf-8")

    state = SimpleNamespace(
        ui_language="japanese",
        provider_var=_FakeVar("OpenAI"),
        model_var=_FakeVar("model-x"),
        monitor_provider_var=_FakeVar("Ollama"),
        monitor_model_var=_FakeVar(""),
    )
    main.App.collect_error_logs(state)
    assert errors == []
    assert notices

    # 非 POSIX では _copy_private_log_file も shutil.copy2 を使い os.open を使わない
    src_copy = tmp_path / "non_posix_src.log"
    dst_copy = tmp_path / "non_posix_dst.log"
    src_copy.write_text("win copy\n", encoding="utf-8")
    main._copy_private_log_file(src_copy, dst_copy)
    assert dst_copy.read_text(encoding="utf-8") == "win copy\n"
    assert os_open_calls == []


@pytest.mark.skipif(os.name != "posix", reason="POSIX file permissions only")
def test_legacy_migration_and_data_root_relocation_copy_logs_as_0600_without_touching_others(tmp_path, monkeypatch):
    """移行・保存先変更でコピーするログは 0600（内容・mtime 保持、移行元 0644 維持、既存 0600 維持、ログ以外は従来どおり）。"""
    import queue as queue_mod

    paths = _isolate_perm_paths(tmp_path / "current_root", monkeypatch)
    current_root = tmp_path / "current_root"
    monkeypatch.setattr(main, "OUTPUT_ROOT", current_root / "翻訳結果")
    monkeypatch.setattr(main, "WORK_STATE_ROOT", current_root / "作業データ")
    monkeypatch.setattr(main, "MIGRATION_STATE_PATH", current_root / "作業データ" / "migration_state.json")
    monkeypatch.setattr(main, "DEFAULT_GLOSSARY", current_root / "設定" / "glossary.json")
    monkeypatch.setattr(main, "STATS_PATH", current_root / "設定" / "model_stats.json")
    monkeypatch.setattr(main, "PROFILES_PATH", current_root / "設定" / "model_profiles.json")
    monkeypatch.setattr(main, "SAVED_STEAM_ROOTS_PATH", current_root / "設定" / "steam_library_roots.json")
    monkeypatch.setattr(main, "MOD_STATUS_CACHE_PATH", current_root / "キャッシュ" / "mod_translation_status_cache.json")
    monkeypatch.setattr(main, "MOD_CLASSIFICATION_CACHE_PATH", current_root / "キャッシュ" / "mod_classification_cache.json")
    monkeypatch.setattr(main, "MOD_RELATION_OVERRIDES_PATH", current_root / "キャッシュ" / "mod_relation_overrides.json")
    monkeypatch.setattr(main, "TRANSLATION_STATUS_STATE_PATH", current_root / "作業データ" / "translation_status_state.json")
    monkeypatch.setattr(main, "DIAGNOSTIC_STATE_PATH", current_root / "作業データ" / "diagnostic_state.json")
    monkeypatch.setattr(main, "SHARED_MOD_STATE_CACHE_PATH", current_root / "キャッシュ" / "shared_mod_state_cache.json")
    monkeypatch.setattr(main, "APP_PREFS_PATH", current_root / "設定" / "app_preferences.json")
    monkeypatch.setattr(main, "WORKSPACE_STATE_PATH", current_root / "作業データ" / "workspace_state.json")
    monkeypatch.setattr(main, "CACHE_REGISTRY_PATH", current_root / "キャッシュ" / "cache_registry.json")

    legacy_root = tmp_path / "legacy_root"
    src_err = legacy_root / "ログ" / "エラー" / "old.log"
    src_zip = legacy_root / "ログ" / "診断" / "diag.zip"
    src_crash = legacy_root / "ログ" / "エラー" / "native_crash_reports" / "crash.ips"
    src_newer = legacy_root / "ログ" / "エラー" / "existing_private.log"
    src_glossary = legacy_root / "設定" / "glossary.json"
    for fp, body in (
        (src_err, "legacy error body\n"),
        (src_zip, "zip-bytes"),
        (src_crash, "crash-report\n"),
        (src_newer, "newer legacy body\n"),
        (src_glossary, '{"King": "王"}\n'),
    ):
        fp.parent.mkdir(parents=True, exist_ok=True)
        fp.write_text(body, encoding="utf-8")
        os.chmod(fp, 0o644)

    fixed_mtime = 1_700_000_123
    os.utime(src_err, (fixed_mtime, fixed_mtime))
    os.utime(src_newer, (fixed_mtime + 100, fixed_mtime + 100))

    # 既存の移行先 0600 ファイル（移行元より古い mtime）→ 上書き後も 0600 を維持すること
    dst_existing = paths["error_root"] / "existing_private.log"
    dst_existing.write_text("older private body\n", encoding="utf-8")
    os.chmod(dst_existing, 0o600)
    os.utime(dst_existing, (fixed_mtime, fixed_mtime))

    empty_home = tmp_path / "empty_home"
    empty_home.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(main.Path, "home", classmethod(lambda cls: empty_home))
    monkeypatch.setattr(main, "_legacy_data_roots", lambda: [legacy_root])

    old_umask = os.umask(0o022)
    try:
        # 1. 旧データ移行の実経路
        result = main._migrate_legacy_generated_data()
        assert result["copied"] >= 5

        dst_err = paths["error_root"] / "old.log"
        dst_zip = paths["diag_root"] / "diag.zip"
        dst_crash = paths["error_root"] / "native_crash_reports" / "crash.ips"
        dst_glossary = current_root / "設定" / "glossary.json"

        assert dst_err.read_text(encoding="utf-8") == "legacy error body\n"
        assert int(dst_err.stat().st_mtime) == fixed_mtime
        assert stat.S_IMODE(dst_err.stat().st_mode) == 0o600
        assert stat.S_IMODE(dst_zip.stat().st_mode) == 0o600
        assert stat.S_IMODE(dst_crash.stat().st_mode) == 0o600
        assert dst_existing.read_text(encoding="utf-8") == "newer legacy body\n"
        assert stat.S_IMODE(dst_existing.stat().st_mode) == 0o600
        # 移行元の権限は変えない
        assert stat.S_IMODE(src_err.stat().st_mode) == 0o644
        assert stat.S_IMODE(src_newer.stat().st_mode) == 0o644
        # ログ以外のファイルは従来どおり（0644 のまま）
        assert stat.S_IMODE(dst_glossary.stat().st_mode) == 0o644

        # 2. 保存先変更（App.change_data_root）の実経路
        reloc_src_log = paths["error_root"] / "reloc_0644.log"
        reloc_src_log.write_text("reloc log body\n", encoding="utf-8")
        os.chmod(reloc_src_log, 0o644)
        os.utime(reloc_src_log, (fixed_mtime + 50, fixed_mtime + 50))

        reloc_src_zip = paths["diag_root"] / "reloc_0644.zip"
        reloc_src_zip.write_text("reloc zip", encoding="utf-8")
        os.chmod(reloc_src_zip, 0o644)

        reloc_target_parent = tmp_path / "reloc_parent"
        reloc_target_parent.mkdir(parents=True, exist_ok=True)
        reloc_target_root = reloc_target_parent / main.DATA_FOLDER_NAME
        reloc_existing = reloc_target_root / "ログ" / "エラー" / "reloc_0644.log"
        reloc_existing.parent.mkdir(parents=True, exist_ok=True)
        reloc_existing.write_text("existing 0600 before reloc\n", encoding="utf-8")
        os.chmod(reloc_existing, 0o600)

        monkeypatch.setattr(main, "_data_root_env_override", lambda: None)
        monkeypatch.setattr(main.filedialog, "askdirectory", lambda **_kw: str(reloc_target_parent))
        monkeypatch.setattr(main.messagebox, "askyesnocancel", lambda *_a, **_kw: True)
        monkeypatch.setattr(main.messagebox, "showinfo", lambda *_a, **_kw: None)
        monkeypatch.setattr(main.messagebox, "showerror", lambda *_a, **_kw: None)

        events = queue_mod.Queue()
        state = SimpleNamespace(
            _active_file_operation_names=lambda: [],
            data_root_move_thread=None,
            glossary_path_var=_FakeVar(str(dst_glossary)),
            queue_items=[],
            progress_text=_FakeVar(""),
            events=events,
            _refresh_operation_states=lambda: None,
        )
        main.App.change_data_root(state)
        assert state.data_root_move_thread is not None
        state.data_root_move_thread.join(timeout=10)
        kind, _payload = events.get(timeout=2)
        assert kind == "data_root_copy_error"
        assert reloc_existing.read_text() == "existing 0600 before reloc\n"
        assert stat.S_IMODE(reloc_existing.stat().st_mode) == 0o600
        assert not (reloc_target_root / "設定").exists()
        reloc_target_parent = tmp_path / "empty_parent"
        reloc_target_root = reloc_target_parent / main.DATA_FOLDER_NAME
        state.data_root_move_thread = None
        main.App.change_data_root(state)
        state.data_root_move_thread.join(timeout=10)
        kind, _payload = events.get(timeout=2)
        assert kind == "data_root_copy_done"

        reloc_dst_log = reloc_target_root / "ログ" / "エラー" / "reloc_0644.log"
        reloc_dst_zip = reloc_target_root / "ログ" / "診断" / "reloc_0644.zip"
        reloc_dst_glossary = reloc_target_root / "設定" / "glossary.json"

        assert reloc_dst_log.read_text(encoding="utf-8") == "reloc log body\n"
        assert int(reloc_dst_log.stat().st_mtime) == fixed_mtime + 50
        assert stat.S_IMODE(reloc_dst_log.stat().st_mode) == 0o600
        assert stat.S_IMODE(reloc_dst_zip.stat().st_mode) == 0o600
        # 移行元の権限は変えない
        assert stat.S_IMODE(reloc_src_log.stat().st_mode) == 0o644
        assert stat.S_IMODE(reloc_src_zip.stat().st_mode) == 0o644
        # ログ以外のファイルは従来どおり（0644 のまま）
        assert stat.S_IMODE(reloc_dst_glossary.stat().st_mode) == 0o644
    finally:
        os.umask(old_umask)


@pytest.mark.skipif(os.name != "posix", reason="POSIX file permissions only")
def test_copy_private_log_rejects_samefile_and_special_file_without_modifying_source(tmp_path):
    """停止1(a): 同一実体（同パス・ハードリンク）は SameFileError、FIFO は SpecialFileError で元を壊さない。"""
    import shutil

    src = tmp_path / "source.log"
    src.write_text("important original log\n", encoding="utf-8")
    os.chmod(src, 0o644)

    # 1. 同じパス
    with pytest.raises(shutil.SameFileError):
        main._copy_private_log_file(src, src)
    assert src.read_text(encoding="utf-8") == "important original log\n"
    assert stat.S_IMODE(src.stat().st_mode) == 0o644

    # 2. ハードリンク（同一実体）
    hardlink = tmp_path / "source_hardlink.log"
    os.link(src, hardlink)
    with pytest.raises(shutil.SameFileError):
        main._copy_private_log_file(src, hardlink)
    assert src.read_text(encoding="utf-8") == "important original log\n"
    assert stat.S_IMODE(src.stat().st_mode) == 0o644

    # 3. 特殊ファイル（FIFO）
    fifo = tmp_path / "pipe.fifo"
    os.mkfifo(fifo)
    dst = tmp_path / "fifo_copy.log"
    with pytest.raises(shutil.SpecialFileError):
        main._copy_private_log_file(fifo, dst)
    assert not dst.exists()


@pytest.mark.skipif(os.name != "posix", reason="POSIX file permissions only")
def test_copy_private_log_failure_leaves_existing_destination_intact_and_cleans_temp(tmp_path, monkeypatch):
    """停止1(b): 書き込み途中で失敗しても既存コピー先の内容・権限を変えず、一時ファイルを残さない。"""
    src = tmp_path / "src.log"
    src.write_text("new secret log content\n", encoding="utf-8")
    os.chmod(src, 0o644)

    dst_dir = tmp_path / "dst_dir"
    dst_dir.mkdir()
    dst = dst_dir / "existing.log"
    dst.write_text("original dst content\n", encoding="utf-8")
    os.chmod(dst, 0o644)

    def _fail_mid_write(fsrc, fdst, *_a, **_kw):
        fdst.write(fsrc.read(5))
        raise OSError("simulated disk full")

    monkeypatch.setattr(main.shutil, "copyfileobj", _fail_mid_write)
    with pytest.raises(OSError, match="simulated disk full"):
        main._copy_private_log_file(src, dst)

    assert dst.read_text(encoding="utf-8") == "original dst content\n"
    assert stat.S_IMODE(dst.stat().st_mode) == 0o644
    assert src.read_text(encoding="utf-8") == "new secret log content\n"
    # 一時ファイルが残っていないこと
    assert sorted(p.name for p in dst_dir.iterdir()) == ["existing.log"]


@pytest.mark.skipif(os.name != "posix", reason="POSIX file permissions only")
def test_data_root_relocation_does_not_chmod_symlink_outside_log_dir_pointing_to_log(tmp_path, monkeypatch):
    """停止2(a): ログ外のシンボリックリンクがログ配下を指していても 0600 にしない。"""
    old_root = tmp_path / "old_root"
    new_root = tmp_path / "new_root"
    log_file = old_root / main.LOG_ROOT.name / "エラー" / "inside.log"
    log_file.parent.mkdir(parents=True, exist_ok=True)
    log_file.write_text("inside log\n", encoding="utf-8")
    os.chmod(log_file, 0o644)

    outside_link = old_root / "設定" / "link_to_log.txt"
    outside_link.parent.mkdir(parents=True, exist_ok=True)
    os.symlink(log_file, outside_link)

    old_umask = os.umask(0o022)
    try:
        main._copy_data_root_tree(old_root, new_root)
    finally:
        os.umask(old_umask)

    copied_inside = new_root / main.LOG_ROOT.name / "エラー" / "inside.log"
    copied_outside = new_root / "設定" / "link_to_log.txt"
    assert stat.S_IMODE(copied_inside.stat().st_mode) == 0o600
    assert stat.S_IMODE(copied_outside.stat().st_mode) == 0o644


def test_data_root_relocation_non_posix_skips_resolve_and_private_copy(tmp_path, monkeypatch):
    """停止2(b): 非 POSIX 相当では resolve() も _copy_private_log_file も呼ばず従来 copytree を使う。"""
    old_root = tmp_path / "old_win_root"
    new_root = tmp_path / "new_win_root"
    log_file = old_root / main.LOG_ROOT.name / "エラー" / "a.log"
    cfg_file = old_root / "設定" / "b.json"
    log_file.parent.mkdir(parents=True, exist_ok=True)
    cfg_file.parent.mkdir(parents=True, exist_ok=True)
    log_file.write_text("log a\n", encoding="utf-8")
    cfg_file.write_text("{}\n", encoding="utf-8")

    monkeypatch.setattr(main, "_use_posix_private_mode", lambda: False)
    monkeypatch.setattr(
        main,
        "_copy_private_log_file",
        lambda *_a, **_kw: (_ for _ in ()).throw(AssertionError("_copy_private_log_file must not be called")),
    )
    monkeypatch.setattr(
        Path,
        "resolve",
        lambda self, strict=False: (_ for _ in ()).throw(AssertionError("resolve must not be called on non-POSIX")),
    )

    main._copy_data_root_tree(old_root, new_root)
    assert (new_root / main.LOG_ROOT.name / "エラー" / "a.log").read_text(encoding="utf-8") == "log a\n"
    assert (new_root / "設定" / "b.json").read_text(encoding="utf-8") == "{}\n"


@pytest.mark.skipif(os.name != "posix", reason="POSIX file permissions only")
def test_copy_private_log_handles_255_byte_filename_and_closes_fd_on_src_open_error(tmp_path, monkeypatch):
    """停止1: 255バイト上限名のログを保存先変更で0600コピーでき、src open失敗時に出力fdが漏れない。"""
    import errno
    import gc

    # 1. 255 バイト長のファイル名での保存先変更が成功し 0600 になる
    old_root = tmp_path / "old_long"
    new_root = tmp_path / "new_long"
    long_name = "a" * 251 + ".log"
    assert len(long_name.encode("utf-8")) == 255
    src_long = old_root / main.LOG_ROOT.name / "エラー" / long_name
    src_long.parent.mkdir(parents=True, exist_ok=True)
    src_long.write_text("long filename log\n", encoding="utf-8")
    os.chmod(src_long, 0o644)

    old_umask = os.umask(0o022)
    try:
        main._copy_data_root_tree(old_root, new_root)
    finally:
        os.umask(old_umask)

    dst_long = new_root / main.LOG_ROOT.name / "エラー" / long_name
    assert dst_long.read_text(encoding="utf-8") == "long filename log\n"
    assert stat.S_IMODE(dst_long.stat().st_mode) == 0o600

    # 2. コピー元を開けないとき出力 fd が即座に閉じられ（GC 待ちせず）、一時ファイルも残らない
    src_unreadable = tmp_path / "unreadable.log"
    src_unreadable.write_text("cannot read\n", encoding="utf-8")
    dst_dir = tmp_path / "fd_dst"
    dst_dir.mkdir()
    dst_target = dst_dir / "target.log"

    opened_handles = []
    opened_raw_fds = []
    orig_fdopen = os.fdopen
    orig_path_open = Path.open

    def _track_fdopen(fd, *a, **kw):
        opened_raw_fds.append(fd)
        fh = orig_fdopen(fd, *a, **kw)
        opened_handles.append(fh)
        return fh

    def _fail_src_open(self, mode="r", *a, **kw):
        if self == src_unreadable and "r" in mode:
            raise PermissionError("simulated unreadable source")
        return orig_path_open(self, mode, *a, **kw)

    monkeypatch.setattr(main.os, "fdopen", _track_fdopen)
    monkeypatch.setattr(Path, "open", _fail_src_open)

    gc_was_enabled = gc.isenabled()
    gc.disable()
    try:
        with pytest.raises(PermissionError, match="simulated unreadable source"):
            main._copy_private_log_file(src_unreadable, dst_target)
        assert opened_handles
        assert all(fh.closed for fh in opened_handles)
        for raw_fd in opened_raw_fds:
            with pytest.raises(OSError) as fd_err:
                os.fstat(raw_fd)
            assert fd_err.value.errno == errno.EBADF
        assert list(dst_dir.iterdir()) == []
    finally:
        if gc_was_enabled:
            gc.enable()


@pytest.mark.skipif(os.name != "posix", reason="POSIX file permissions only")
def test_native_crash_import_uses_private_copy_and_preserves_samefile_source(tmp_path, monkeypatch):
    """停止2: macOS クラッシュ報告の取り込み先が同一実体なら SameFileError で元を空にせず、通常取り込みは 0600。"""
    paths = _isolate_perm_paths(tmp_path, monkeypatch)
    fake_home = tmp_path / "fake_home"
    diag_dir = fake_home / "Library" / "Logs" / "DiagnosticReports"
    diag_dir.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(main.sys, "platform", "darwin")
    monkeypatch.setattr(main.Path, "home", classmethod(lambda cls: fake_home))
    monkeypatch.setattr(main.time, "time", lambda: 1700000000.0)

    crash_body = "Date/Time: 2026-11-30\nException Type: EXC_CRASH\n"
    src_same = diag_dir / "ParadoxLocalizationTranslator-same.ips"
    src_same.write_text(crash_body, encoding="utf-8")
    os.chmod(src_same, 0o644)

    archive_dir = paths["error_root"] / "native_crash_reports"
    archive_dir.mkdir(parents=True, exist_ok=True)
    # 既存同名＋タイムスタンプ付き宛先が src_same と同一実体（ハードリンク）になる状況を再現
    (archive_dir / src_same.name).write_text("older copy\n", encoding="utf-8")
    same_target = archive_dir / f"{src_same.stem}_1700000000{src_same.suffix}"
    os.link(src_same, same_target)

    # 通常の別クラッシュ報告も同時に取り込む
    src_normal = diag_dir / "ParadoxLocalizationTranslator-normal.ips"
    src_normal.write_text(crash_body, encoding="utf-8")
    os.chmod(src_normal, 0o644)

    old_umask = os.umask(0o022)
    try:
        main._collect_native_crash_reports()
    finally:
        os.umask(old_umask)

    # 同一実体の元報告が空にならずそのまま残ること、およびエラーログに SameFileError が記録されること
    assert src_same.read_text(encoding="utf-8") == crash_body
    error_log = paths["error_root"] / "errors_20261130.log"
    assert "SameFileError" in error_log.read_text(encoding="utf-8")
    # 通常の取り込み先は 0600 かつ内容一致
    copied_normal = archive_dir / src_normal.name
    assert copied_normal.read_text(encoding="utf-8") == crash_body
    assert stat.S_IMODE(copied_normal.stat().st_mode) == 0o600
