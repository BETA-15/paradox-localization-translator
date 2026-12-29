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
    app.glossary_path_var.set("")  # already loaded from this workspace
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
    monkeypatch.setattr(main, "_confirm_differential", answer)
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
    preview = catalog["u1.resume_send"].format(model="my-model", total=43, batch=17)
    assert all(value in preview for value in ("my-model", "43", "17"))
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


@pytest.mark.parametrize("failure", ["dialog", "save", "decline", "last"])
def test_retry_does_not_block_new_chinese_work(startup, monkeypatch, failure):
    app, advance = startup
    save = main.core.save_json
    def write(path, data, *args, **kw):
        if path == {"save": main.WORKSPACE_STATE_PATH, "last": main.SESSION_PATH,
                    "decline": main.RESUME_STATE_PATH}.get(failure):
            raise OSError("disk full")
        return save(path, data, *args, **kw)

    def respond(*args):
        if failure == "dialog":
            raise RuntimeError("no dialog")
        return failure != "decline"

    with monkeypatch.context() as m:
        m.setattr(main.messagebox, "askyesno", respond)
        m.setattr(main.core, "save_json", write)
        m.setattr(main, "record_error", MagicMock())
        try:
            advance(550)
        except (OSError, RuntimeError):
            assert failure in ("dialog", "last")
    app.chinese_queue_items = [{"mod_name": "Lake", "input": "source", "output": "out"}]
    app._workspace_autosave_tick()
    workspace = main.core.load_json(main.WORKSPACE_STATE_PATH, {})
    assert workspace["chinese_translation"]["queue"][0]["mod_name"] == "Lake"
    if failure != "last":
        assert app._load_resume_candidate()[0]["queue"][0]["mod_name"] == "Sea"


@pytest.mark.parametrize("mode", ["normal", "chinese"])
@pytest.mark.parametrize("prior_model", ["m", "other"])
def test_estimate_merges_history_without_touching_current(startup, monkeypatch, tmp_path, mode, prior_model):
    app, advance = startup
    monkeypatch.setattr(main.messagebox, "askyesno", lambda *args: True)
    advance(550)
    app.chinese_progress_var = Var()
    app.model_var.set("m")
    app.preset_var.set("General")
    app.provider_var.set("Ollama")
    app.glossary_path_var.set("")
    src = "english" if mode == "normal" else "simp_chinese"
    path = tmp_path / ("x_l_" + src + ".yml")
    path.write_text("l_" + src + ':\n' + ''.join(f' k{i}:0 "Bank {i}"\n' for i in range(4)))
    def key(i, model):
        return main.core.translation_cache_key("Ollama", model, "General", src, f"Bank {i}", {},
            translation_mode="standard" if mode == "normal" else "chinese_basis")
    old = tmp_path / "old" / "cache.json"
    cache = tmp_path / "now" / "cache.json"
    main.core.save_cache(old, {key(0, prior_model): "過去", key(1, "m"): "古い"})
    main.core.save_cache(cache, {key(1, "m"): "手直し", key(2, "m"): "銀行"})
    item = dict(input=str(path), cache=str(cache), target_lang="japanese")
    app._find_previous_cache = MagicMock(return_value=old)
    app._translation_status_missing_for_item = MagicMock(return_value={"count": 4})
    before = dict(item), cache.read_bytes()
    app._start_differential_prepare([(0, item)], mode)
    payload = dict(app.events.queue)["differential_prepare_done"]
    assert (item, cache.read_bytes()) == before
    assert not (cache.parent / "diff_report.json").exists()
    assert payload[-2:] == ((1, 0) if prior_model == "m" else (2, 1))
    plan = payload[1][0]
    assert plan["cache"][key(1, "m")] == "手直し"


@pytest.mark.parametrize("lang", main.i18n.UI_LANGUAGES)
def test_diff_modal_defaults_to_cancel(startup, monkeypatch, lang):
    app, _ = startup
    main.i18n.set_ui_language(lang)
    modal = MagicMock()
    modal.return_value.go.return_value = 1
    monkeypatch.setattr(main.simpledialog, "SimpleDialog", modal)
    assert not main._confirm_differential(app, "message")
    options = modal.call_args.kwargs
    assert options["default"] == options["cancel"] == 1
    assert options["buttons"] == [main.i18n.t("u1.start_translation"), main.i18n.t("u6.cancel")]


@pytest.mark.parametrize("mode", ["normal", "chinese"])
def test_dictionary_and_notes_are_frozen_at_estimate(startup, monkeypatch, tmp_path, mode):
    app, advance = startup
    monkeypatch.setattr(main.messagebox, "askyesno", lambda *args: True)
    advance(550)
    chinese = mode == "chinese"
    src = "simp_chinese" if chinese else "english"
    path = tmp_path / ("sea_l_" + src + ".yml")
    path.write_text("l_" + src + ':\n' + ''.join(f' k{i}:0 "Bank {i}"\n' for i in range(4)))
    cache = tmp_path / "cache.json"
    terms = tmp_path / "terms.json"
    notes = main.core.glossary_variants_path(terms)
    main.core.save_json(terms, {"Bank": "銀行"})
    main.core.save_json(notes, {"Bank": {"note": "bank-original"}})
    app.glossary_path_var.set(str(terms))
    app.chinese_progress_var = Var()
    app.provider_var.set("Ollama")
    app.model_var.set("m")
    app.preset_var.set("General")
    item = dict(input=str(path), cache=str(cache), target_lang="japanese")
    app._prepare_differential_cache = MagicMock(return_value={"counts": {"added": 4}})
    main.core.save_cache(cache, {
        main.core.translation_cache_key("Ollama", "m", "General", src, f"Bank {i}", {"Bank": "銀行"},
            translation_mode="chinese_basis" if chinese else "standard"): "銀行" for i in (1, 2)})
    app._start_differential_prepare([(0, item)], mode)
    args = dict(app.events.queue)["differential_prepare_done"]
    assert args[-2:] == (2, 0)
    main.core.save_json(terms, {"Bank": "金融機関"})
    main.core.save_json(notes, {"Bank": {"note": "bank-changed"}})
    plan = args[1][0]
    controller = main.core.TranslationController()
    controller.confirmed_dictionaries = {"japanese": plan["dictionary"]}
    controller.update_runtime_settings(glossary_path=str(terms), model="other")
    assert main.core._qa_glossary(controller, "japanese", *plan["dictionary"]) == (
        {"Bank": "銀行"}, {"Bank": {"note": "bank-original"}})
    run = main.core.run_chinese_basis_translation if chinese else main.core.run_translation
    calls = []
    def fake(provider, url, model, user, system, *a, **kw):
        calls.append((model, user))
        return "0|||銀行"
    monkeypatch.setattr(main.core, "call_llm_raw", fake)
    run(path, tmp_path / "out", model="m", provider="Ollama", controller=controller,
        cache_path=cache, glossary_path=terms, batch_size=1, workers=1, auto_qa=False)
    assert calls == [("m", "0|||Bank 0"), ("m", "0|||Bank 3")]


def test_retry_snapshot_survives_a_new_normal_save_without_replacing_it(startup, monkeypatch):
    app, advance = startup
    monkeypatch.setattr(main.messagebox, "askyesno", MagicMock(side_effect=RuntimeError("dialog")))
    with pytest.raises(RuntimeError):
        advance(550)
    app.queue_items = [dict(mod_name="Later", input="new", output="out")]
    app._write_session_file(active=True, restore_on_launch=True)
    app._workspace_autosave_tick()
    saved = main.core.load_json(main.WORKSPACE_STATE_PATH, {})
    assert saved["normal_translation"]["queue"][0]["mod_name"] == "Later"
    assert saved["pending_resume"]["queue"][0]["mod_name"] == "Sea"
    assert not saved["pending_resume"]["restore_on_launch"]


def test_invalid_registry_is_not_moved_during_estimate(startup, tmp_path, monkeypatch):
    app, _ = startup
    registry = tmp_path / "bad.json"
    registry.write_bytes(b"{")
    monkeypatch.setattr(main, "CACHE_REGISTRY_PATH", registry)
    monkeypatch.setattr(main, "record_error", MagicMock())
    assert app._find_previous_cache(tmp_path) is None
    assert registry.read_bytes() == b"{"


@pytest.mark.parametrize("newer_fallback", [False, True])
def test_restore_unions_folders_preferring_latest_state(startup, tmp_path, monkeypatch, newer_fallback):
    app, advance = startup
    monkeypatch.setattr(main.messagebox, "askyesno", lambda *a: True)
    advance(550)
    def entry(name, status):
        return dict(input=str(tmp_path / name), mod_name=name, status=status, target_lang="japanese", output=str(tmp_path / "out"))
    app.queue_items = [entry("first", "new"), entry("both", "current"), entry("last", "new")]
    app._save_workspace_state()
    old = entry("both", "fallback")
    old["input"] += "/."
    assert app.restore_session(dict(queue=[old, entry("older", "old")],
                                    saved_at_ns=app._workspace_saved_at_ns() + (1 if newer_fallback else -1)))
    restored = main.core.load_json(main.WORKSPACE_STATE_PATH, {})["normal_translation"]["queue"]
    assert [row["mod_name"] for row in restored] == ["first", "both", "last", "older"]
    assert restored[1]["status"] == ("fallback" if newer_fallback else "current")


@pytest.mark.parametrize("chinese", [True, False])
def test_approved_sources_ignore_changed_and_added_files(startup, tmp_path, monkeypatch, chinese):
    app, advance = startup
    monkeypatch.setattr(main.messagebox, "askyesno", lambda *a: True)
    advance(550)
    src = "simp_chinese" if chinese else "english"
    folder = tmp_path / "source"
    folder.mkdir()
    path = folder / f"sea_l_{src}.yml"
    path.write_text(f'l_{src}:\n k:0 "Approved only"\n')
    item = dict(input=str(folder), output=str(tmp_path / "out"), cache=str(tmp_path / "cache.json"),
                target_lang="japanese")
    app._prepare_differential_cache = MagicMock(return_value={"counts": {"added": 1}})
    app.chinese_progress_var = Var()
    app.glossary_path_var.set("")
    app._start_differential_prepare([(0, item)], "chinese" if chinese else "normal")
    args = dict(app.events.queue)["differential_prepare_done"]
    assert args[-2:] == (1, 0)
    path.write_text(f'l_{src}:\n k:0 "Changed"\n extra:0 "New row"\n')
    (folder / f"extra_l_{src}.yml").write_bytes(path.read_bytes())
    snapshot = args[1][0]["source"]
    with main.core.approved_source(snapshot):
        assert main.core.gather_yml_files(folder) == [path]
        assert main.core.parse_localization_file(path)[1] == {"k": "Approved only"}
    assert snapshot.has_new_rows()


@pytest.mark.parametrize("raw", [b"{", b"[]", b'{"broken":42}'])
def test_registry_is_rebuilt_only_after_start(startup, tmp_path, monkeypatch, raw):
    app, _ = startup
    registry = tmp_path / "cache_registry.json"
    monkeypatch.setattr(main, "CACHE_REGISTRY_PATH", registry)
    monkeypatch.setattr(main, "CACHE_ROOT", tmp_path)
    cache = tmp_path / "history" / main.core.CACHE_FILE_NAME
    main.core.save_cache(cache, {"ok": "手直し"})
    main.core.save_source_manifest(cache, {"input": str(tmp_path.resolve()), "files": {},
                                          "language_filter": "simp_chinese"})
    registry.write_bytes(raw)
    assert app._find_previous_cache(tmp_path, mode="chinese") == cache
    assert registry.read_bytes() == raw and not list(tmp_path.glob("cache_registry.json.*"))
    main._repair_registry()
    assert main.core.load_cache(cache) == {"ok": "手直し"}
    assert main.core.load_json(registry, {})[str(tmp_path.resolve())][0]["cache"] == str(cache)
    assert [p.read_bytes() for p in tmp_path.glob("cache_registry.json.*")] == [raw]


@pytest.mark.parametrize("change,expected", [
    ({"target_lang": "korean"}, 2), ({"output": "another"}, 2),
    ({"mode": "chinese"}, 2), ({"input": "another"}, 2), ({}, 1),
    ({"mode": "unknown"}, 2), ({"output": ""}, 2), ({"target_lang": None}, 2),
])
def test_resume_only_merges_matching_jobs(startup, tmp_path, change, expected):
    app, _ = startup
    first = dict(input=str(tmp_path / "folder"), target_lang="japanese", mode="normal",
                 output=str(tmp_path / "out"), queue_item_id="id", extra_rules="A")
    second = dict(first, extra_rules="B", **change)
    for key in ("input", "output"):
        if second[key] == "another":
            second[key] = str(tmp_path / key)
    app.queue_items = [first]
    assert app.restore_session(dict(queue=[second], saved_at_ns=10**20))
    saved = main.core.load_json(main.WORKSPACE_STATE_PATH, {})["normal_translation"]["queue"]
    assert len(saved) == expected
    assert [it["extra_rules"] for it in saved] == (["B"] if expected == 1 else ["A", "B"])
    assert len({it["queue_item_id"] for it in saved}) == expected


def test_resume_only_restores_jobs_not_shared_settings(startup, tmp_path):
    app, _ = startup
    app.model_var.set("current")
    app.batch_var.set(9)
    app.extra_rules_var.set("manual")
    app.glossary_path_var.set("")
    app.normalize_spacing_var.set(False)
    old = dict(model="old", batch=2, extra_rules="older", glossary="other.json", normalize_spacing=True)
    assert app.restore_session(dict(queue=[dict(input=str(tmp_path), output=str(tmp_path/"out"),
                                               extra_rules="job")], settings=old))
    assert app.model_var.get() == "current"
    assert app.batch_var.get() == 9 and app.extra_rules_var.get() == "manual"
    assert app.glossary_path_var.get() == "" and not app.normalize_spacing_var.get()
    assert app.queue_items[0]["extra_rules"] == "job"


@pytest.mark.parametrize("mode", ["diff", "full"])
def test_confirm_restored_job_before_reset_or_connection(startup, tmp_path, monkeypatch, mode):
    app, advance = startup
    monkeypatch.setattr(main.messagebox, "askyesno", lambda *a: True)
    advance(550)
    app.model_var.set("selected-model")
    app.batch_var.set(9)
    app.glossary_path_var.set("")
    item = app.queue_items[0]
    (tmp_path / "sample_l_english.yml").write_text('l_english:\n a:0 "Bank A"\n b:0 "Bank B"\n')
    app._selected_normal_queue_entries = lambda: [(0, item)]
    app._ask_translation_mode = lambda *a: mode
    app._prepare_differential_cache = MagicMock(return_value={"counts": {"added": 2}})
    app._begin_llm_preflight = MagicMock()
    ask = MagicMock(return_value=False)
    monkeypatch.setattr(main, "_confirm_differential", ask)
    before = dict(item)
    app.start_queue()
    events = dict(app.events.queue)
    if "differential_prepare_done" in events:
        app._apply_differential_prepare_done(*events["differential_prepare_done"])
    ask.assert_called_once()
    message = ask.call_args.args[1]
    assert "selected-model" in message and "2行" in message and "9行" in message
    app._begin_llm_preflight.assert_not_called()
    assert before == item


@pytest.mark.parametrize("second_rule,expected", [("A", ["A"]), ("B", ["A", "B"])])
def test_same_checkpoint_has_no_newest_job_for_conflicting_instructions(tmp_path, second_rule, expected):
    row = dict(input=str(tmp_path), output=str(tmp_path / "out"), target_lang="japanese",
               queue_item_id="one", extra_rules="A")
    saved = dict(queue=[row, dict(row, queue_item_id="two", extra_rules=second_rule)], saved_at_ns=1)
    rows, idx = main._merge_resume_queue([], -1, saved, 0)
    assert [r["extra_rules"] for r in rows] == expected
    restored, _ = main._merge_resume_queue(rows, idx, saved, 2)
    assert [r["extra_rules"] for r in restored] == expected


def test_newer_instructions_do_not_leave_a_stale_copy_of_the_same_job(tmp_path):
    row = dict(input=str(tmp_path), output=str(tmp_path / "out"), target_lang="japanese",
               queue_item_id="one", extra_rules="A")
    other = dict(row, queue_item_id="two", extra_rules="")
    saved = dict(queue=[row, dict(other, extra_rules="B")], saved_at_ns=2)
    rows, idx = main._merge_resume_queue([row, other], 0, saved, 1)
    assert [r["extra_rules"] for r in rows] == ["A", "B"]
    rows, idx = main._merge_resume_queue(rows, idx, dict(queue=[row, other], saved_at_ns=1), 2)
    assert [r["extra_rules"] for r in rows] == ["A", "B"]
