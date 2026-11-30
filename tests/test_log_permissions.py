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
    assert os_open_calls == []
