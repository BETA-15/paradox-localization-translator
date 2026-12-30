"""Regression coverage for controls cropped in the translation search tab."""

import json
import os
import sys
import threading

import pytest


@pytest.fixture(scope="module")
def search_app(tmp_path_factory):
    if os.environ.get("PLT_GUI_TESTS") != "1":
        pytest.skip("requires a Tk display (PLT_GUI_TESTS=1)")

    import main

    preferences = tmp_path_factory.mktemp("search-layout") / "app_preferences.json"
    preferences.write_text(json.dumps({"ui_language": "french"}))
    previous_language = main.i18n.get_ui_language()
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(main, "APP_PREFS_PATH", preferences)
        patch.setattr(main.App, "after", lambda *_args: None)
        patch.setattr(sys, "excepthook", sys.excepthook)
        patch.setattr(threading, "excepthook", threading.excepthook)
        app = main.App()
        try:
            app.notebook.select(app.tab_search)
            app.update_idletasks()
            yield app, main.i18n
        finally:
            app.destroy()
            main.i18n.set_ui_language(previous_language)


def assert_button_fits(parent, label):
    button, = (child for child in parent.winfo_children()
               if child.winfo_class() == "TButton" and child.cget("text") == label)
    assert button.winfo_ismapped(), label
    assert button.winfo_width() >= button.winfo_reqwidth(), label
    assert button.winfo_height() >= button.winfo_reqheight(), label
    assert button.winfo_x() + button.winfo_width() <= parent.winfo_width(), label
    assert button.winfo_y() + button.winfo_height() <= parent.winfo_height(), label


def test_target_mod_buttons_fit(search_app):
    app, i18n = search_app
    target = app.search_mod_list.master.master
    actions = target.grid_slaves(row=0, column=1)[0]
    for key in ("u3.refresh_mods", "u3.select_all", "u3.deselect_all"):
        assert_button_fits(actions, i18n.t(key))


def test_save_translation_button_fits(search_app):
    app, i18n = search_app
    assert_button_fits(app.search_edit_text.master, i18n.t("u3.save_japanese"))


def test_focus_moves_from_editor_to_save_button(search_app):
    app, i18n = search_app
    editor = app.search_edit_text
    next_widget = editor.tk_focusNext()
    assert next_widget.master is editor.master
    assert next_widget.winfo_class() == "TButton"
    assert next_widget.cget("text") == i18n.t("u3.save_japanese")


def test_search_controls_fit_at_minimum_size(search_app):
    app, i18n = search_app
    previous = app.geometry()
    selection = app.search_selected_var.get()
    try:
        app.geometry("%dx%d" % app.minsize())
        app.update()
        assert (app.winfo_width(), app.winfo_height()) == app.minsize()
        assert_button_fits(app.search_edit_text.master, i18n.t("u3.save_japanese"))
        target = app.search_mod_list.master.master
        actions = target.grid_slaves(row=0, column=1)[0]
        for key in ("u3.refresh_mods", "u3.select_all", "u3.deselect_all"):
            assert_button_fits(actions, i18n.t(key))
        app.search_selected_var.set("Sea / localization / japanese\nsea_l_japanese.yml / k0")
        app.update_idletasks()
        assert_button_fits(app.search_edit_text.master, i18n.t("u3.save_japanese"))
        assert app.search_edit_text.winfo_ismapped()
        assert app.search_edit_text.winfo_height() >= app.search_edit_text.winfo_reqheight()
        assert app.search_tree.winfo_ismapped()
    finally:
        app.search_selected_var.set(selection)
        app.geometry(previous)
        app.update_idletasks()
