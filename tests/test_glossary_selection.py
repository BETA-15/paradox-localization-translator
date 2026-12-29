from queue import Queue
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

import main
import translator_core as core


UNSUPPORTED = ("trad_chinese", "zh_tw", "portuguese", "pt_pt")


def state(path, target="japanese"):
    app = SimpleNamespace(
        glossary_path_var=Mock(), glossary_lang_var=Mock(), glossary_actual_path_var=Mock(),
        glossary_tree=Mock(), progress_text=Mock(), auto_glossary_controller=None,
        glossary_import_busy=False, glossary_import_thread=None, events=Queue(),
        _set_glossary_import_busy=Mock(), _refresh_auto_glossary_tree=Mock(),
    )
    app.glossary_path_var.get.return_value = str(path)
    app.glossary_lang_var.get.return_value = main._target_lang_choice(target)
    app.glossary_tree.get_children.return_value = []
    app._glossary_variant_metadata = main.App._glossary_variant_metadata.__get__(app)
    app.load_glossary_ui = main.App.load_glossary_ui.__get__(app)
    app.save_glossary_ui = main.App.save_glossary_ui.__get__(app)
    return app


@pytest.mark.parametrize("silent", [True, False])
def test_rejected_glossary_updates_both_empty_table_headings(tmp_path, monkeypatch, silent):
    path = tmp_path / "my_japanese.json"
    core.save_json(path, {"Bank": "銀行"})
    app = state(path)
    app.auto_glossary_tree = Mock()
    app.auto_glossary_tree.get_children.return_value = []
    monkeypatch.setattr(main, "fit_tree_headings", Mock())
    monkeypatch.setattr(main.messagebox, "showerror", Mock())
    assert app.load_glossary_ui(silent=True)
    trees = (app.glossary_tree, app.auto_glossary_tree)
    for tree in trees:
        tree.heading.assert_called_with("dst", text=main.i18n.t("lang.japanese"))
        tree.get_children.return_value = ["old"]
    app.glossary_lang_var.get.return_value = main._target_lang_choice("korean")
    assert app.load_glossary_ui(silent=silent) is False
    for tree in trees:
        tree.delete.assert_called_once_with("old")
        tree.heading.assert_called_with("dst", text=main.i18n.t("lang.korean"))


@pytest.mark.parametrize("tag", [*core.TARGET_LANGUAGES, *UNSUPPORTED])
def test_wrong_selection_stops_before_edit_or_import(tmp_path, monkeypatch, tag):
    target = "korean" if tag == "japanese" else "japanese"
    path = tmp_path / f"user_{tag}.json"
    core.save_json(path, {"Harbor": "existing"})
    core.save_json(core.glossary_variants_path(path), {"Harbor": {"note": "existing"}})
    before = {f: f.read_bytes() for f in tmp_path.iterdir()}
    app = state(path, target)
    messages = []
    prompt = Mock(side_effect=["Bank", "銀行"])
    monkeypatch.setattr(main, "fit_tree_headings", Mock())
    monkeypatch.setattr(main.messagebox, "showerror", lambda title, msg: messages.append(msg))
    monkeypatch.setattr(main.simpledialog, "askstring", prompt)
    monkeypatch.setattr(main.filedialog, "askopenfilename", lambda **kw: str(path))
    monkeypatch.setattr(main.threading, "Thread", Mock())
    main.App.pick_glossary(app)
    main.App.add_glossary_term(app)
    assert {f: f.read_bytes() for f in tmp_path.iterdir()} == before
    prompt.assert_not_called()
    app.glossary_tree.insert.assert_not_called()
    assert not main.App._start_glossary_import_thread(app, Mock())
    app._set_glossary_import_busy.assert_not_called()
    assert main._selected_glossary_path(app) is None
    reason = main.i18n.t("lang." + tag) if tag in core.TARGET_LANGUAGES else main.i18n.t("glossary.unsupported")
    assert reason in app.glossary_actual_path_var.set.call_args.args[0]
    assert any(reason in msg for msg in messages)


@pytest.mark.parametrize("tag", UNSUPPORTED)
@pytest.mark.parametrize("target", core.TARGET_LANGUAGES)
def test_unsupported_suffix_not_a_base_or_direct_path(tmp_path, tag, target):
    path = tmp_path / f"user_{tag.upper()}.json"
    core.save_json(path, {"Bank": "wrong"})
    core.save_json(core.glossary_path_for_language(path, target), {"Bank": "wrong"})
    assert core._translation_dictionary(path, target, resolved=True) == ({}, {})
    assert core._translation_dictionary(path, target) == ({}, {})
    events = Queue()
    assert main._queue_glossary(events, "log", path, target) is None
    assert main.i18n.t("glossary.unsupported") in events.get_nowait()[1]


def test_import_worker_rechecks_captured_destination(tmp_path):
    path = tmp_path / "user_korean.json"
    core.save_json(path, {"Bank": "은행"})
    before = path.read_bytes()
    app = state(path)
    app.glossary_import_target_path = str(path)
    app.glossary_import_target_lang = "japanese"
    main.App._finish_import_candidates_in_worker(app, [{"source": "Harbor", "preferred": "港"}], "test")
    assert path.read_bytes() == before
    assert not core.glossary_variants_path(path).exists()
    event, message = app.events.get_nowait()
    assert "error" in event and main.i18n.t("lang.korean") in message


def test_dialog_cannot_redirect_new_entry(tmp_path, monkeypatch):
    path = tmp_path / "my_personal_terms.json"
    core.save_json(path, {"Bank": "銀行"})
    app = state(path)
    monkeypatch.setattr(main, "fit_tree_headings", Mock())
    monkeypatch.setattr(main.messagebox, "showerror", Mock())
    assert app.load_glossary_ui(silent=True)
    def redirect(*args, **kw):
        app.glossary_path_var.get.return_value = str(tmp_path / "new_korean.json")
        app.glossary_lang_var.get.return_value = main._target_lang_choice("korean")
        return "new"
    monkeypatch.setattr(main.simpledialog, "askstring", redirect)
    main.App.add_glossary_term(app)
    assert list(tmp_path.iterdir()) == [path]
    assert core.load_glossary(path) == {"Bank": "銀行"}


@pytest.mark.parametrize("target", core.TARGET_LANGUAGES)
def test_custom_base_and_direct_selection(tmp_path, target):
    base = tmp_path / "my_custom_terms.json"
    direct = core.glossary_path_for_language(base, target)
    assert main._selected_glossary_path(state(base, target)) == direct
    assert main._selected_glossary_path(state(direct, target)) == direct


def test_paratranz_rechecks_language_at_import(tmp_path, monkeypatch):
    from collections import Counter
    path = tmp_path / "user_korean.json"
    core.save_json(path, {"Bank": "은행"})
    before = path.read_bytes()
    app = state(path, "korean")
    app._show_glossary_import_text = Mock()
    language, mode, destination = Mock(), Mock(), Mock()
    language.get.return_value = main._target_lang_choice("korean")
    mode.get.return_value = "replace"
    monkeypatch.setattr(main.tk, "Toplevel", Mock())
    monkeypatch.setattr(main.tk, "StringVar", Mock(side_effect=[language, mode, destination]))
    monkeypatch.setattr(main, "ttk", Mock())
    monkeypatch.setattr(main, "WrappingLabel", Mock())
    monkeypatch.setattr(main.messagebox, "showerror", Mock())
    main.App.confirm_paratranz_import(app, dict(counts=Counter(), rules=[], note_rules=[], short_terms=[]))
    assert str(path) in destination.set.call_args.args[0]
    language.get.return_value = main._target_lang_choice("japanese")
    language.trace_add.call_args.args[1]()
    assert main.i18n.t("lang.korean") in destination.set.call_args.args[0]
    main.ttk.Button.call_args_list[0].kwargs["command"]()
    main.messagebox.showerror.assert_called_once()
    assert path.read_bytes() == before and list(tmp_path.iterdir()) == [path]


def test_no_direct_path_builder_in_ui():
    import ast
    from pathlib import Path
    for module in (core, main):
        tree = ast.parse(Path(module.__file__).read_text(encoding="utf-8"))
        calls = [node for node in ast.walk(tree) if isinstance(node, ast.Call) and
                 getattr(node.func, "attr", getattr(node.func, "id", None)) == "glossary_path_for_language"]
        assert len(calls) == (1 if module is core else 0)
        if module is core:
            resolver = next(n for n in tree.body if getattr(n, "name", None) == "translation_glossary_path")
            assert calls[0] in ast.walk(resolver)
