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


@pytest.mark.parametrize("failure", ["dialog", "save", "decline_save", "missing_write"])
def test_failed_decision_leaves_checkpoint_eligible(startup, monkeypatch, failure):
    app, advance = startup
    source = main.RESUME_STATE_PATH
    if failure == "decline_save":
        source.rename(main.SESSION_PATH)
        source = main.SESSION_PATH
    before = source.read_bytes()
    save = main.core.save_json

    def fault(path, *args, **kwargs):
        if failure == "missing_write" and path == main.WORKSPACE_STATE_PATH:
            return
        if path == (main.RESUME_STATE_PATH if failure == "decline_save" else main.WORKSPACE_STATE_PATH):
            raise OSError("no space")
        return save(path, *args, **kwargs)

    def answer(*args):
        if failure == "dialog":
            raise RuntimeError("dialog unavailable")
        return failure in ("save", "missing_write")

    monkeypatch.setattr(main.messagebox, "askyesno", answer)
    monkeypatch.setattr(main, "record_error", MagicMock())
    with monkeypatch.context() as mp:
        mp.setattr(main.core, "save_json", fault)
        try:
            advance(550)
        except RuntimeError:
            assert failure == "dialog"
    app._workspace_autosave_tick()
    for name in ("_save_translation_status_state", "_save_diagnostic_state", "_save_shared_mod_state_cache"):
        monkeypatch.setattr(app, name, MagicMock())
    app._save_exit_state()
    assert source.read_bytes() == before
    assert app._load_resume_candidate()[0]["queue"][0]["mod_name"] == "Sea"


@pytest.mark.parametrize("only", [True, False])
def test_decline_archives_latest_session(startup, monkeypatch, only):
    app, advance = startup
    data = main.core.load_json(main.RESUME_STATE_PATH, {})
    data["queue"][0]["mod_name"] = "Newest"
    data["saved_at_ns"] += 1
    main.core.save_json(main.SESSION_PATH, data)
    if only:
        main.RESUME_STATE_PATH.unlink()
    answer = MagicMock(return_value=False)
    monkeypatch.setattr(main.messagebox, "askyesno", answer)
    advance(550)
    saved = main.core.load_json(main.RESUME_STATE_PATH, {})
    assert saved["queue"][0]["mod_name"] == "Newest"
    assert not app._load_resume_candidate()[0]
    assert "いいえ" in answer.call_args.args[1] and "次回" in answer.call_args.args[1]


def test_legacy_checkpoint_inherits_matching_blank_workspace(startup, monkeypatch):
    app, advance = startup
    data = main.core.load_json(main.RESUME_STATE_PATH, {})
    data["queue"][0]["queue_item_id"] = "Sea-1"
    data.update(checkpoint={}, settings={"glossary": str(main.DEFAULT_GLOSSARY)})
    main.core.save_json(main.RESUME_STATE_PATH, data)
    app._workspace_restore_data = {"glossary": {"path": ""}, "normal_translation": {"queue": data["queue"]}}
    monkeypatch.setattr(main.messagebox, "askyesno", lambda *args: True)
    advance(550)
    assert app.glossary_path_var.get() == ""
    app.translation_start_settings = {"glossary": None}
    monkeypatch.setattr(main.threading, "main_thread", lambda: None)
    assert app._settings_dict()["glossary"] == ""


@pytest.mark.parametrize("mode", ["normal", "chinese"])
@pytest.mark.parametrize("choice", [True, False])
def test_diff_retranslation_confirmed_before_preflight(startup, monkeypatch, tmp_path, mode, choice):
    app, advance = startup
    monkeypatch.setattr(main.messagebox, "askyesno", lambda *args: True)
    advance(550)
    src = "english" if mode == "normal" else "simp_chinese"
    path = tmp_path / ("sea_l_" + src + ".yml")
    path.write_text("l_" + src + ':\n' + ''.join(f' k{i}:0 "Bank {i}"\n' for i in range(4)))
    cache = tmp_path / "cache.json"
    item = {"input": str(path), "cache": str(cache), "target_lang": "japanese"}
    app.provider_var.set("Ollama")
    app.model_var.set("m")
    app.preset_var.set("General")
    app.glossary_path_var.set("")
    key = main.core.translation_cache_key("Ollama", "m", "General", src, "Bank 0", {"Bank": "旧訳"},
                                          translation_mode="standard" if mode == "normal" else "chinese_basis")
    main.core.save_cache(cache, {key: "銀行"})
    app._prepare_differential_cache = MagicMock(return_value={"counts": {"added": 4}})
    app._ensure_item_cache = MagicMock(return_value=str(cache))
    app._refresh_chinese_queue_tree = MagicMock()
    app.chinese_progress_var = Var()
    app._start_normal_selected = app._start_chinese_selected = MagicMock()
    app.queue_items = app.chinese_queue_items = [item]
    answer = MagicMock(return_value=choice)
    monkeypatch.setattr(main.messagebox, "askyesno", answer)
    app._start_differential_prepare([(0, item)], mode)
    kind, args = app.events.get_nowait()
    while kind != "differential_prepare_done":
        assert kind != "differential_prepare_error", args
        kind, args = app.events.get_nowait()
    app._apply_differential_prepare_done(*args)
    answer.assert_called_once()
    prompt = answer.call_args.args[1]
    assert "1行" in prompt and "4行" in prompt and "料金" in prompt
    assert app._start_normal_selected.call_count == int(choice)


def test_restored_empty_field_does_not_show_default_terms(startup, monkeypatch):
    app, _ = startup
    main.core.save_json(main.DEFAULT_GLOSSARY, {"Bank": "既定語"})
    app.glossary_path_var.set("")
    app.glossary_tree = MagicMock()
    app.auto_glossary_tree = MagicMock()
    app.glossary_actual_path_var = Var()
    monkeypatch.setattr(main, "fit_tree_headings", MagicMock())
    app._refresh_glossary_import_language_labels = MagicMock()
    main._reload_restored_glossary(app)
    assert app.glossary_actual_path_var.get() == main.i18n.t("u1.no_glossary")
    app.glossary_tree.insert.assert_not_called()


@pytest.mark.parametrize("lang", main.i18n.UI_LANGUAGES)
def test_retranslation_notice_in_each_language(lang):
    catalog = main.i18n.strings(lang)
    msg = catalog["u1.diff_resend_fee"].format(total=43, repeated=17)
    assert "43" in msg and "17" in msg
    assert catalog["u7.restore_retry"] and catalog["u1.diff_settings_changed"]
    assert catalog["u7.unfinished_work_remains_from_your_last"].split("{source_note}")[1].strip()


@pytest.mark.parametrize("same_job", [True, False])
def test_default_selection_not_lost_to_stale_blank(startup, monkeypatch, same_job):
    app, advance = startup
    data = main.core.load_json(main.RESUME_STATE_PATH, {})
    data["queue"][0]["queue_item_id"] = "Sea-1"
    data.update(state_revision=5, settings={"glossary": str(main.DEFAULT_GLOSSARY)})
    main.core.save_json(main.RESUME_STATE_PATH, data)
    app._workspace_restore_data = {
        "revision": 4 if same_job else 5, "glossary": {"path": ""},
        "normal_translation": {"queue": [{"queue_item_id": "Sea-1" if same_job else "Other"}]},
    }
    monkeypatch.setattr(main.messagebox, "askyesno", lambda *args: True)
    advance(550)
    assert app.glossary_path_var.get() == str(main.DEFAULT_GLOSSARY)


@pytest.mark.parametrize("mode", ["normal", "chinese"])
def test_diff_aborts_if_glossary_changes_while_connecting(startup, monkeypatch, mode):
    app, advance = startup
    monkeypatch.setattr(main.messagebox, "askyesno", lambda *args, **kwargs: True)
    advance(550)
    app.chinese_queue_items = app.queue_items
    app._begin_llm_preflight = MagicMock()
    app._start_chinese_selected = app._start_normal_selected = MagicMock()
    monkeypatch.setattr(main, "_validate_endpoint_url_field", lambda *a, **k: ("unused", True))
    notify = MagicMock()
    monkeypatch.setattr(main.messagebox, "showinfo", notify)
    start = main.App._start_normal_selected if mode == "normal" else main.App._start_chinese_selected
    start(app, [0], diff_requested=True)
    app.glossary_path_var.set("changed.json")
    app._begin_llm_preflight.call_args.args[1]()
    app._start_normal_selected.assert_not_called()
    notify.assert_called_once()
