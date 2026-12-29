"""Exercise App.__init__ and the actual startup timers without a display."""
import heapq
import itertools
import sys
import threading
from unittest.mock import MagicMock

import pytest

import main


class Var:
    def __init__(self, *args, value="", **kwargs):
        self.value = value

    def trace_add(self, mode, callback):
        pass

    def get(self):
        return self.value

    def set(self, value):
        self.value = value


@pytest.fixture
def startup(tmp_path, monkeypatch):
    old_root = main.DATA_ROOT
    old_lang = main.i18n.get_ui_language()
    main._configure_data_root(tmp_path)
    main.core.save_json(main.APP_PREFS_PATH, {"ui_language": "japanese"})
    for obj in (sys, threading):
        monkeypatch.setattr(obj, "excepthook", obj.excepthook)
    monkeypatch.setattr(main, "_collect_native_crash_reports", lambda: None)
    monkeypatch.setattr(main.faulthandler, "enable", lambda **kw: None)
    monkeypatch.setattr(main.BaseTk, "__init__", lambda self: setattr(self, "tk", None))
    for name in ("StringVar", "IntVar", "BooleanVar", "DoubleVar"):
        monkeypatch.setattr(main.tk, name, Var)
    for name in ("title", "geometry", "minsize", "protocol", "_refresh_queue_tree",
                 "_refresh_operation_states", "_close_llm_connection_alert"):
        monkeypatch.setattr(main.App, name, MagicMock())
    for name in ("winfo_screenwidth", "winfo_screenheight"):
        monkeypatch.setattr(main.App, name, lambda self: 1200)

    def widgets(app):
        app.notebook = MagicMock()
        app.notebook.select.return_value = ""
        app.model_combo = {}
        app.chinese_target_lang_var = Var(value=main.core.DEFAULT_TARGET_LANG)

    monkeypatch.setattr(main.App, "_build_ui", widgets)
    monkeypatch.setattr(main.core, "list_models", lambda *a, **kw: ["m"])
    # Finish both model lookups immediately, then let the real event poller run.
    monkeypatch.setattr(threading.Thread, "start", lambda thread: thread.run())
    timers = []
    serial = itertools.count()
    now = 0

    def after(app, delay, callback, *args):
        heapq.heappush(timers, (now + delay, next(serial), callback, args))

    monkeypatch.setattr(main.App, "after", after)
    save = main.core.save_json

    def trace(path, data, *args, **kwargs):
        if path == main.WORKSPACE_STATE_PATH:
            print(now, "saved", data["reason"], len(data["normal_translation"]["queue"]))
        return save(path, data, *args, **kwargs)

    monkeypatch.setattr(main.core, "save_json", trace)
    main.core.save_json(main.RESUME_STATE_PATH, {
        "queue": [{"mod_name": "Sea", "input": str(tmp_path), "output": str(tmp_path / "out")}],
        "active": True, "restore_on_launch": True, "saved_at_ns": 1,
    })
    app = main.App()

    def advance(until):
        nonlocal now
        while timers and timers[0][0] <= until:
            now, _, cb, args = heapq.heappop(timers)
            print(now, cb.__name__)
            cb(*args)

    try:
        yield app, advance
    finally:
        if app._fatal_log_handle:
            app._fatal_log_handle.close()
        main._configure_data_root(old_root)
        main.i18n.set_ui_language(old_lang)


@pytest.mark.parametrize("accept", [True, False])
def test_fast_model_list_does_not_hide_resume(startup, monkeypatch, accept):
    app, advance = startup
    calls = []

    def answer(*args):
        calls.append(True)
        app._save_workspace_state("during_modal")
        assert not main.WORKSPACE_STATE_PATH.exists()
        return accept

    monkeypatch.setattr(main.messagebox, "askyesno", answer)
    advance(550)
    assert calls == [True]
    assert [q["mod_name"] for q in app.queue_items] == (["Sea"] if accept else [])
    app._save_workspace_state("after_decision")
    assert main.core.load_json(main.WORKSPACE_STATE_PATH, {})["reason"] == "after_decision"


def test_close_before_restore_keeps_checkpoint(startup, monkeypatch):
    app, advance = startup
    before = main.RESUME_STATE_PATH.read_bytes()
    for name in ("_save_translation_status_state", "_save_diagnostic_state", "_save_shared_mod_state_cache"):
        monkeypatch.setattr(app, name, MagicMock())
    advance(500)
    app._save_exit_state()
    assert main.RESUME_STATE_PATH.read_bytes() == before
    assert not main.WORKSPACE_STATE_PATH.exists()


def test_completed_work_does_not_prompt_and_can_save(startup, monkeypatch):
    app, advance = startup
    main.core.save_json(main.RESUME_STATE_PATH, {"active": False, "restore_on_launch": False,
                                               "queue": [{"mod_name": "Sea"}]})
    prompt = MagicMock()
    monkeypatch.setattr(main.messagebox, "askyesno", prompt)
    advance(550)
    prompt.assert_not_called()
    app._save_workspace_state("after_startup")
    assert main.core.load_json(main.WORKSPACE_STATE_PATH, {})["reason"] == "after_startup"
