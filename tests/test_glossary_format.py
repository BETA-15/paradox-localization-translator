from __future__ import annotations

import importlib
import json
import os
import tempfile
from pathlib import Path
from types import SimpleNamespace

import pytest

import translator_core as core

os.environ["PARADOX_TRANSLATOR_DATA_ROOT"] = tempfile.mkdtemp(prefix="plt-glossary-test-")
main = importlib.import_module("main")


class FakeVar:
    def __init__(self, value=""):
        self.value = value

    def get(self):
        return self.value

    def set(self, value):
        self.value = value


class FakeTree:
    def __init__(self, rows=()):
        self.rows = {str(index): row for index, row in enumerate(rows)}
        self.next_id = len(self.rows)

    def get_children(self):
        return tuple(self.rows)

    def delete(self, row_id):
        del self.rows[row_id]

    def insert(self, parent, position, *, values):
        row_id = str(self.next_id)
        self.next_id += 1
        self.rows[row_id] = values
        return row_id

    def item(self, row_id, option=None, *, values=None):
        if values is not None:
            if row_id not in self.rows:
                raise KeyError(row_id)
            self.rows[row_id] = values
            return
        assert option == "values"
        return self.rows[row_id]


@pytest.fixture
def ui(monkeypatch):
    errors = []
    records = []
    monkeypatch.setattr(main.messagebox, "showerror", lambda *args: errors.append(args))
    monkeypatch.setattr(main, "record_error", lambda *args, **kwargs: records.append((args, kwargs)))
    state = SimpleNamespace(
        glossary_path_var=FakeVar(),
        progress_text=FakeVar(),
        glossary_tree=FakeTree([("Existing", "既存")]),
        auto_glossary_tree=FakeTree([("Automatic", "自動", "名称")]),
        _glossary_variant_metadata=lambda: {},
    )
    state.load_glossary_ui = main.App.load_glossary_ui.__get__(state)
    state.save_glossary_ui = main.App.save_glossary_ui.__get__(state)
    state._refresh_auto_glossary_tree = main.App._refresh_auto_glossary_tree.__get__(state)
    return state, errors, records


@pytest.fixture
def paratranz_file(tmp_path):
    path = tmp_path / "paratranz.json"
    path.write_text(json.dumps([
        {"id": 1, "term": "Protectorate", "translation": "保護国", "variants": []},
        {"id": 2, "term": "Empire", "translation": "帝国", "variants": []},
    ], ensure_ascii=False), encoding="utf-8")
    return path


def test_missing_glossary_has_no_problem(tmp_path):
    assert core.glossary_file_problem(tmp_path / "missing.json") == ""


@pytest.mark.parametrize("encoding", ["utf-8", "utf-8-sig", "utf-16", "utf-32"])
def test_dict_glossary_has_no_problem(tmp_path, encoding):
    path = tmp_path / "glossary.json"
    path.write_text('{"Empire": "帝国"}', encoding=encoding)
    assert core.glossary_file_problem(path) == ""


def test_paratranz_format_is_explained(paratranz_file):
    problem = core.glossary_file_problem(paratranz_file)
    assert "対応していない形式" in problem
    assert "リスト形式" in problem
    assert "ParaTranz" in problem


@pytest.mark.parametrize("content", ["[]", "null", "42", '"term"'])
def test_other_non_dict_formats_are_rejected(tmp_path, content):
    path = tmp_path / "glossary.json"
    path.write_text(content, encoding="utf-8")
    assert "対応していない形式" in core.glossary_file_problem(path)


def test_broken_json_reports_line_number(tmp_path):
    path = tmp_path / "broken.json"
    path.write_text('{\n"Empire":\n}', encoding="utf-8")
    assert "3行目" in core.glossary_file_problem(path)


def test_unreadable_glossary_reports_problem(tmp_path):
    assert core.glossary_file_problem(tmp_path)


def test_load_glossary_keeps_legacy_list_behavior(paratranz_file):
    assert core.load_glossary(paratranz_file) == {}


def test_bad_load_preserves_both_trees_and_blocks_save(ui, paratranz_file):
    state, errors, records = ui
    state.glossary_path_var.set(str(paratranz_file))
    original = paratranz_file.read_bytes()
    state.load_glossary_ui()
    assert len(errors) == 1
    assert list(state.glossary_tree.rows.values()) == [("Existing", "既存")]
    assert list(state.auto_glossary_tree.rows.values()) == [("Automatic", "自動", "名称")]
    assert state._glossary_unsafe_path == paratranz_file.resolve()
    state.save_glossary_ui()
    assert len(errors) == 2
    assert "別の名前で保存" in errors[-1][1]
    assert paratranz_file.read_bytes() == original


def test_silent_bad_load_records_problem_without_dialog(ui, paratranz_file):
    state, errors, records = ui
    state.glossary_path_var.set(str(paratranz_file))
    state.load_glossary_ui(silent=True)
    assert errors == []
    assert records
    assert "対応していない形式" in state.progress_text.get()
    assert state._glossary_unsafe_path == paratranz_file.resolve()
    assert list(state.glossary_tree.rows.values()) == [("Existing", "既存")]


@pytest.mark.parametrize("content", ['[{"term":"Empire","translation":"帝国"}]', "{broken"])
def test_save_checks_existing_file_without_prior_load(ui, tmp_path, content):
    state, errors, records = ui
    path = tmp_path / "unsafe.json"
    path.write_text(content, encoding="utf-8")
    state.glossary_path_var.set(str(path))
    original = path.read_bytes()
    state.save_glossary_ui()
    assert len(errors) == 1
    assert path.read_bytes() == original


def test_remembered_unsafe_path_stays_blocked_after_file_removal(ui, paratranz_file):
    state, errors, records = ui
    state.glossary_path_var.set(str(paratranz_file))
    state.load_glossary_ui()
    paratranz_file.unlink()
    state.glossary_path_var.set(str(paratranz_file.parent / "." / paratranz_file.name))
    state.save_glossary_ui()
    assert len(errors) == 2
    assert not paratranz_file.exists()


def test_valid_load_and_save_clears_guard_after_path_change(ui, tmp_path, paratranz_file):
    state, errors, records = ui
    state.glossary_path_var.set(str(paratranz_file))
    state.load_glossary_ui()
    path = tmp_path / "valid.json"
    path.write_text('{"Empire": "帝国"}', encoding="utf-8")
    state.glossary_path_var.set(str(path))
    state.load_glossary_ui()
    assert state._glossary_unsafe_path is None
    assert list(state.glossary_tree.rows.values()) == [("Empire", "帝国")]
    assert state.auto_glossary_tree.rows == {}
    state.glossary_tree.insert("", "end", values=("Protectorate", "保護国"))
    state.save_glossary_ui()
    assert len(errors) == 1
    assert core.load_glossary(path) == {"Empire": "帝国", "Protectorate": "保護国"}


def test_save_to_new_name_is_allowed_after_bad_load(ui, tmp_path, paratranz_file):
    state, errors, records = ui
    state.glossary_path_var.set(str(paratranz_file))
    original = paratranz_file.read_bytes()
    state.load_glossary_ui()
    path = tmp_path / "new.json"
    state.glossary_path_var.set(str(path))
    state.save_glossary_ui()
    assert len(errors) == 1
    assert core.load_glossary(path) == {"Existing": "既存", "Automatic": "自動"}
    assert paratranz_file.read_bytes() == original


def test_load_glossary_handles_list_null_dict_number_and_string_values(tmp_path):
    """R1176: 配列は空白でない最初の文字列を採用し、空配列・null・辞書は除外、文字列と数値は維持する。"""
    path = tmp_path / "mixed_values.json"
    path.write_text(
        json.dumps(
            {
                "Empire": "帝国",
                "EmptyStr": "",
                "Duke": ["公爵", "大公"],
                "Vassal": ["", "   ", None, 42, {"ja": "無視"}, ["入れ子"], "封臣", "家臣"],
                "EmptyList": [],
                "BlankList": ["", "   ", "\t\n"],
                "NonStrList": [None, 123, {"ja": "辞書"}, ["配列"]],
                "NullTerm": None,
                "DictTerm": {"primary": "訳語"},
                "Year": 1836,
                "Rate": 1.5,
                "": "空キー",
                "   ": ["空白キー"],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    loaded = core.load_glossary(path)

    assert loaded == {
        "Empire": "帝国",
        "EmptyStr": "",
        "Duke": "公爵",
        "Vassal": "封臣",
        "Year": "1836",
        "Rate": "1.5",
    }
    assert "EmptyList" not in loaded
    assert "BlankList" not in loaded
    assert "NonStrList" not in loaded
    assert "NullTerm" not in loaded
    assert "DictTerm" not in loaded


def test_save_glossary_preserves_arrays_updates_head_deletes_removed_and_keeps_unloaded(tmp_path):
    """R1179 規則1・2・3・4・6: 保存直前に生の値と突き合わせ、配列・未読込語・削除・文字列を正しく扱う。"""
    path = tmp_path / "glossary.json"
    path.write_text(
        json.dumps(
            {
                "Unchanged": ["公爵", "大公"],
                "UnchangedPadded": ["", "  ", None, "封臣", "家臣"],
                "EditedNew": ["公爵", "大公", "大公", "領主"],
                "EditedToSecond": ["公爵", "大公", "領主"],
                "RemovedArray": ["消す訳", "副訳"],
                "RemovedString": "消す文字列",
                "KeepString": "維持",
                "EmptyList": [],
                "BlankList": ["", "   "],
                "NonStrList": [None, 123, {"a": 1}],
                "NullTerm": None,
                "DictTerm": {"primary": "辞書値"},
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    loaded = core.load_glossary(path)
    loaded["EditedNew"] = "侯爵"
    loaded["EditedToSecond"] = "大公"
    del loaded["RemovedArray"]
    del loaded["RemovedString"]
    loaded["Added"] = "新規訳"

    core.save_glossary(path, loaded)
    saved = json.loads(path.read_text(encoding="utf-8"))

    # 規則1: 訳語が変わっていない配列は元の配列そのまま
    assert saved["Unchanged"] == ["公爵", "大公"]
    assert saved["UnchangedPadded"] == ["", "  ", None, "封臣", "家臣"]
    # 規則2: 訳語が変わった配列は新しい値を先頭、元の残りの文字列を後ろ（重複は1つ）
    assert saved["EditedNew"] == ["侯爵", "大公", "領主"]
    assert saved["EditedToSecond"] == ["大公", "領主"]
    # 規則3: 消した語はファイルからも消える
    assert "RemovedArray" not in saved
    assert "RemovedString" not in saved
    # 規則4: 読み込みで除いた語は元の値のまま残る
    assert saved["EmptyList"] == []
    assert saved["BlankList"] == ["", "   "]
    assert saved["NonStrList"] == [None, 123, {"a": 1}]
    assert saved["NullTerm"] is None
    assert saved["DictTerm"] == {"primary": "辞書値"}
    # 規則6: 元から文字列の語・新しく足した語は文字列で書く
    assert saved["KeepString"] == "維持"
    assert saved["Added"] == "新規訳"


def test_save_paratranz_import_merge_preserves_and_replace_overwrites_arrays(tmp_path):
    """R1179 経路1（save_paratranz_import）: merge は配列・未読込語を保ち、replace（規則5）は丸ごと置き換える。"""
    initial = {
        "Duke": ["公爵", "大公"],
        "Empire": "帝国",
        "EmptyList": [],
        "NullTerm": None,
        "DictTerm": {"note": "raw"},
    }
    classified = core.classify_paratranz_glossary([
        {"id": 1, "term": "Duke", "translation": "侯爵", "variants": []},
        {"id": 2, "term": "Protectorate", "translation": "保護国", "variants": []},
    ])

    merge_path = tmp_path / "merge.json"
    merge_path.write_text(json.dumps(initial, ensure_ascii=False), encoding="utf-8")
    result = core.save_paratranz_import(merge_path, classified, "merge")
    assert result["counts"]["conflicts"] == 1
    saved_merge = json.loads(merge_path.read_text(encoding="utf-8"))
    assert saved_merge["Duke"] == ["公爵", "大公"]
    assert saved_merge["Empire"] == "帝国"
    assert saved_merge["Protectorate"] == "保護国"
    assert saved_merge["EmptyList"] == []
    assert saved_merge["NullTerm"] is None
    assert saved_merge["DictTerm"] == {"note": "raw"}

    replace_path = tmp_path / "replace.json"
    replace_path.write_text(json.dumps(initial, ensure_ascii=False), encoding="utf-8")
    core.save_paratranz_import(replace_path, classified, "replace")
    saved_replace = json.loads(replace_path.read_text(encoding="utf-8"))
    assert saved_replace == {"Duke": "侯爵", "Protectorate": "保護国"}


def test_save_auto_glossary_candidates_preserves_arrays_and_unloaded_entries(tmp_path):
    """R1179 経路2（save_auto_glossary_candidates）: preserve_existing=True で既存配列と未読込語を保つ。"""
    path = tmp_path / "glossary.json"
    path.write_text(
        json.dumps(
            {
                "Duke": ["公爵", "大公"],
                "Keep": "維持",
                "EmptyList": [],
                "NullTerm": None,
                "DictTerm": {"k": "v"},
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    core.save_auto_glossary_candidates(
        path,
        [
            {"source": "Duke", "preferred": "別訳", "term_kind": "term"},
            {"source": "Baron", "preferred": "男爵", "term_kind": "term"},
        ],
        preserve_existing=True,
    )
    saved = json.loads(path.read_text(encoding="utf-8"))
    assert saved["Duke"] == ["公爵", "大公"]
    assert saved["Keep"] == "維持"
    assert saved["Baron"] == "男爵"
    assert saved["EmptyList"] == []
    assert saved["NullTerm"] is None
    assert saved["DictTerm"] == {"k": "v"}


def test_save_review_glossary_term_preserves_other_arrays_and_updates_edited_head(tmp_path, monkeypatch):
    """R1179 経路3（main.App.save_review_glossary_term）: 別語保存で既存配列を保ち、配列語上書きで先頭のみ更新する。"""
    path = tmp_path / "glossary.json"
    path.write_text(
        json.dumps(
            {
                "Duke": ["公爵", "大公", "領主"],
                "Count": ["伯爵", "カウント"],
                "NullTerm": None,
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    class FakeText:
        def __init__(self, value=""):
            self.value = value

        def get(self, *_args):
            return self.value

    monkeypatch.setattr(main.messagebox, "askyesno", lambda *args: True)
    monkeypatch.setattr(main.messagebox, "showinfo", lambda *args: None)

    state = SimpleNamespace(
        review_dst_var=FakeVar("sample_l_japanese.yml"),
        review_target_path="sample_l_japanese.yml",
        review_target_lang="japanese",
        glossary_path_var=FakeVar(str(path)),
        progress_text=FakeVar(),
        review_source_entries={"k_new": "Baron", "k_edit": "Duke"},
        dst_text=FakeText("男爵"),
        _selected_review_key=lambda: "k_new",
        load_glossary_ui=lambda silent=False: None,
    )
    state.save_review_glossary_term = main.App.save_review_glossary_term.__get__(state)

    # 別語を登録しても既存配列・未読込語が保たれる（規則1・4・6）
    state.save_review_glossary_term()
    saved1 = json.loads(path.read_text(encoding="utf-8"))
    assert saved1["Duke"] == ["公爵", "大公", "領主"]
    assert saved1["Count"] == ["伯爵", "カウント"]
    assert saved1["NullTerm"] is None
    assert saved1["Baron"] == "男爵"

    # 配列語を上書き登録すると先頭だけ変わり、2つ目以降が残る（規則2）
    state._selected_review_key = lambda: "k_edit"
    state.dst_text = FakeText("侯爵")
    state.save_review_glossary_term()
    saved2 = json.loads(path.read_text(encoding="utf-8"))
    assert saved2["Duke"] == ["侯爵", "大公", "領主"]
    assert saved2["Count"] == ["伯爵", "カウント"]
    assert saved2["NullTerm"] is None
    assert saved2["Baron"] == "男爵"


def test_glossary_tab_ui_save_preserves_arrays_edits_head_deletes_removed_and_keeps_unloaded(ui, tmp_path):
    """R1179 経路4（load_glossary_ui → save_glossary_ui）: 規則1・2・3・4・6を画面保存経路で一気通貫確認。"""
    state, errors, _records = ui
    path = tmp_path / "glossary.json"
    path.write_text(
        json.dumps(
            {
                "Unchanged": ["公爵", "大公"],
                "Edited": ["伯爵", "カウント", "領主"],
                "Removed": ["削除対象", "副訳"],
                "Keep": "維持",
                "EmptyList": [],
                "NullTerm": None,
                "DictTerm": {"raw": 1},
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    state.glossary_path_var.set(str(path))
    state.load_glossary_ui()
    assert errors == []

    # 画面ツリー上で Edited を変更、Removed を削除、Added を追加
    for row_id, vals in list(state.glossary_tree.rows.items()):
        if vals[0] == "Edited":
            state.glossary_tree.rows[row_id] = ("Edited", "カウント")
        elif vals[0] == "Removed":
            state.glossary_tree.delete(row_id)
    state.glossary_tree.insert("", "end", values=("Added", "新語"))

    state.save_glossary_ui()
    assert errors == []
    saved = json.loads(path.read_text(encoding="utf-8"))
    assert saved["Unchanged"] == ["公爵", "大公"]
    assert saved["Edited"] == ["カウント", "領主"]
    assert "Removed" not in saved
    assert saved["Keep"] == "維持"
    assert saved["Added"] == "新語"
    assert saved["EmptyList"] == []
    assert saved["NullTerm"] is None
    assert saved["DictTerm"] == {"raw": 1}


@pytest.mark.parametrize("action", ["save_glossary_ui", "edit_glossary_term", "delete_glossary_term", "add_glossary_term"])
def test_r1344_changed_destination(ui, tmp_path, monkeypatch, action):
    state, _, _ = ui
    base = tmp_path / "terms.json"
    base.write_text('{"Old":"旧"}')
    state.glossary_path_var.set(str(base))
    state.load_glossary_ui(silent=True)
    state.glossary_tree.selection = state.glossary_tree.get_children
    mine = tmp_path / "terms_french.json"
    mine.write_text('{"King":"Roi"}')
    original = mine.read_bytes()
    state.glossary_lang_var = FakeVar(main._target_lang_choice("french"))
    answers = iter(["New", "Nouveau"])
    monkeypatch.setattr(main.simpledialog, "askstring", lambda *a, **kw: next(answers))
    getattr(main.App, action)(state)
    expected = {"King": "Roi"}
    if action == "add_glossary_term":
        expected["New"] = "Nouveau"
    else:
        assert mine.read_bytes() == original
    assert core.load_glossary(mine) == expected
    assert dict(state.glossary_tree.rows.values()) == expected


def test_r1344_broken_add_preserves_variants(ui, tmp_path, monkeypatch):
    state, _, _ = ui
    path = tmp_path / "broken.json"
    path.write_text("{broken")
    variants = core.glossary_variants_path(path)
    variants.write_text('{"New": {"kind":"name"}}')
    original = variants.read_bytes()
    state.glossary_path_var.set(str(path))
    answers = iter(["New", "新"])
    monkeypatch.setattr(main.simpledialog, "askstring", lambda *a, **kw: next(answers))
    main.App.add_glossary_term(state)
    assert variants.read_bytes() == original
    assert path.read_text() == "{broken"


def test_r1344_file_appears_after_empty_load(ui, tmp_path):
    state, _, _ = ui
    path = tmp_path / "later.json"
    state.glossary_path_var.set(str(path))
    state.load_glossary_ui(silent=True)
    path.write_text('{"King":"王"}')
    state.save_glossary_ui()
    assert core.load_glossary(path) == {"King": "王"}
    assert dict(state.glossary_tree.rows.values()) == {"King": "王"}


def test_r1344_save_as_new_file(ui, tmp_path):
    state, _, _ = ui
    source = tmp_path / "original.json"
    source.write_text('{"King":"王"}')
    state.glossary_path_var.set(str(source))
    state.load_glossary_ui(silent=True)
    copy = tmp_path / "copy.json"
    state.glossary_path_var.set(str(copy))
    state.save_glossary_ui()
    assert core.load_glossary(copy) == {"King": "王"}


def _broken_metadata(state, tmp_path):
    path = tmp_path / "broken_meta.json"
    path.write_text('{"Alpha":"甲","Zed":"乙"}')
    core.glossary_variants_path(path).write_text('{"Zed":"x"}')
    state._glossary_variant_metadata = main.App._glossary_variant_metadata.__get__(state)
    state._glossary_kind_label = main.App._glossary_kind_label.__get__(state)
    return path


def test_r1344_partial_load_cannot_overwrite_previous(ui, tmp_path):
    state, _, _ = ui
    first = tmp_path / "first.json"
    first.write_text('{"King":"王"}')
    state.glossary_path_var.set(str(first))
    state.load_glossary_ui(silent=True)
    state.glossary_path_var.set(str(_broken_metadata(state, tmp_path)))
    with pytest.raises(AttributeError):
        state.load_glossary_ui(silent=True)
    state.glossary_path_var.set(str(first))
    state.save_glossary_ui()
    assert core.load_glossary(first) == {"King": "王"}


@pytest.fixture
def restored_ui(ui, tmp_path, monkeypatch):
    from test_main_state import _workspace_status_stub

    state, _, records = ui
    workspace = tmp_path / "workspace.json"
    monkeypatch.setattr(main, "WORKSPACE_STATE_PATH", workspace)
    stub = _workspace_status_stub(tmp_path)
    for name, value in vars(stub).items():
        if not hasattr(state, name):
            setattr(state, name, value)
    return state, workspace, records


def test_r1344_metadata_failure_allows_model_restore(restored_ui, tmp_path):
    state, workspace, records = restored_ui
    path = _broken_metadata(state, tmp_path)
    core.save_json(workspace, {"glossary": {"path": str(path)}, "models": {"model": "restored"}})
    main.App._restore_workspace_state(state)
    assert state.model_var.get() == "restored"
    assert records
    assert core.load_glossary(path) == {"Alpha": "甲", "Zed": "乙"}


def test_r1344_restore_then_add(restored_ui, tmp_path, monkeypatch):
    state, workspace, _ = restored_ui
    default = tmp_path / "default.json"
    default.write_text('{"Old":"旧"}')
    state.glossary_path_var.set(str(default))
    state.load_glossary_ui(silent=True)
    mine = tmp_path / "mine.json"
    mine.write_text('{"King":"王","Queen":"女王"}')
    core.save_json(workspace, {"glossary": {"path": str(mine)}})
    main.App._restore_workspace_state(state)
    assert dict(state.glossary_tree.rows.values()) == {"King": "王", "Queen": "女王"}
    answers = iter(["New", "新"])
    monkeypatch.setattr(main.simpledialog, "askstring", lambda *a, **kw: next(answers))
    main.App.add_glossary_term(state)
    assert core.load_glossary(mine) == {"King": "王", "Queen": "女王", "New": "新"}
    assert core.load_glossary(default) == {"Old": "旧"}


@pytest.mark.parametrize("content", ["{broken", '[{"term":"King"}]'])
@pytest.mark.parametrize("route", ["review", "import", "worker", "generation"])
def test_r1368_invalid_destination(ui, tmp_path, monkeypatch, route, content):
    state, errors, _ = ui
    path = tmp_path / "terms.json"
    path.write_text(content)
    variants = core.glossary_variants_path(path)
    variants.write_text('{"New":{"preferred":"旧"}}')
    before = variants.read_bytes()
    raw_path = str(tmp_path) + "/./terms.json"
    state.glossary_path_var.set(raw_path)
    monkeypatch.setattr(main.messagebox, "showinfo", lambda *args: None)
    candidates = [{"source": "New", "preferred": "新"}]
    events = []
    state.events = SimpleNamespace(put=events.append)
    state.auto_glossary_status_var = FakeVar()
    if route == "review":
        state.review_target_lang = "japanese"
        state.review_dst_var = FakeVar("sample_l_japanese.yml")
        state.review_source_entries = {"key": "New"}
        state._selected_review_key = lambda: "key"
        state.dst_text = SimpleNamespace(get=lambda *args: "新")
        main.App.save_review_glossary_term(state)
    elif route == "import":
        main.App._save_imported_glossary_candidates(state, candidates, "test")
    elif route == "worker":
        state.glossary_import_target_path = str(path)
        main.App._finish_import_candidates_in_worker(state, candidates, "test")
    else:
        state._closing = state.glossary_import_busy = False
        state.auto_glossary_controller = None
        state._auto_glossary_pairs_from_origin = lambda origin: [("New", "新")]
        state.provider_var = state.url_var = state.model_var = state.preset_var = state.api_key_var = FakeVar()
        monkeypatch.setattr(main.threading, "Thread", lambda target, **kw: SimpleNamespace(start=target))
        monkeypatch.setattr(core, "build_auto_glossary_candidates", lambda *a, **kw: candidates)
        monkeypatch.setattr(core, "resolve_auto_glossary_conflicts", lambda *a: candidates)
        main.App.start_auto_glossary_generation(state, "review", "japanese")
    assert path.read_text() == content
    assert variants.read_bytes() == before
    assert state.glossary_path_var.get() == raw_path
    if route in ("review", "import"):
        assert errors == [(main.i18n.t("u4.save_error"), main.i18n.t("u4.unsupported_save"))]
    else:
        kind = "glossary_import_save_error" if route == "worker" else "auto_glossary_save_error"
        assert events == [(kind, main.i18n.t("u4.unsupported_save"))]


@pytest.fixture
def manual_and_auto(ui, tmp_path, monkeypatch):
    state, _, _ = ui
    path = tmp_path / "terms.json"
    core.save_json(path, {"Manual": "手動", "Auto": "自動"})
    core.save_json(core.glossary_variants_path(path), {
        "Auto": {"term_kind": "term", "preferred": "自動"},
        "Phrase": {"term_kind": "phrase", "preferred": "候補"},
    })
    state.glossary_path_var.set(str(path))
    state.auto_glossary_kind_filter_vars = {"term": FakeVar(False)}
    for name in ("_glossary_variant_metadata", "_glossary_kind_label", "_refresh_auto_glossary_tree",
                 "_run_glossary_action", "edit_glossary_term", "add_glossary_term"):
        setattr(state, name, getattr(main.App, name).__get__(state))
    state.glossary_note_var = FakeVar()
    state.show_selected_glossary_note = main.App.show_selected_glossary_note.__get__(state)
    state.glossary_tree.selection = state.glossary_tree.get_children
    state.load_glossary_ui(silent=True)
    state._refresh_auto_glossary_tree()
    assert [row[0] for row in state.auto_glossary_tree.rows.values()] == ["Phrase"]
    return state, path


@pytest.mark.parametrize("action", ["add_glossary_term", "edit_glossary_term"])
def test_r1368_manual_wins(manual_and_auto, monkeypatch, action):
    monkeypatch.setattr(main.messagebox, "askyesno", lambda *args: True)
    state, path = manual_and_auto
    answers = iter(["Auto", "新訳"])
    monkeypatch.setattr(main.simpledialog, "askstring", lambda *a, **kw: next(answers))
    state._run_glossary_action(getattr(state, action))
    expected = {"Auto": "新訳"}
    if action == "add_glossary_term":
        expected["Manual"] = "手動"
    assert core.load_glossary(path) == expected
    assert "Auto" not in core.load_json(core.glossary_variants_path(path), {})
    assert dict(state.glossary_tree.rows.values()) == expected


def test_r1368_double_click_preserves_hidden_terms(manual_and_auto, monkeypatch):
    import ast
    import inspect
    import textwrap

    state, path = manual_and_auto
    answers = iter(["Manual", "新訳"])
    monkeypatch.setattr(main.simpledialog, "askstring", lambda *a, **kw: next(answers))
    # Execute the actual binding against a fake tree without constructing Tk widgets.
    callbacks = {}
    state.glossary_tree.bind = callbacks.__setitem__
    tree = ast.parse(textwrap.dedent(inspect.getsource(main.App._build_glossary_tab)))
    binding, = [node for node in ast.walk(tree) if isinstance(node, ast.Call)
                and ast.unparse(node.func) == "self.glossary_tree.bind"
                and ast.literal_eval(node.args[0]) == "<Double-1>"]
    eval(compile(ast.Expression(binding), "<binding>", "eval"), {"self": state})
    callbacks["<Double-1>"](None)
    assert core.load_glossary(path) == {"Manual": "新訳", "Auto": "自動"}


@pytest.mark.parametrize("target", ["Alpha", "Zed", "Auto"])
@pytest.mark.parametrize("accept", [False, True])
def test_r1380_rename_collision(manual_and_auto, monkeypatch, target, accept):
    state, path = manual_and_auto
    original = {"Manual": "手動", "Auto": "自動", "Alpha": "甲", "Zed": "乙"}
    core.save_json(path, original)
    state.load_glossary_ui(silent=True)
    state._refresh_auto_glossary_tree()
    manual = state.glossary_tree
    selected = next(k for k, row in manual.rows.items() if row[0] == "Manual")
    manual.selection = lambda: (selected,)
    rows = list(manual.rows.values()), list(state.auto_glossary_tree.rows.values())
    sidecar = core.glossary_variants_path(path)
    before = path.read_bytes(), sidecar.read_bytes()
    questions = []
    answers = iter([target, "新訳"])
    monkeypatch.setattr(main.simpledialog, "askstring", lambda *a, **kw: next(answers))
    monkeypatch.setattr(main.messagebox, "askyesno", lambda title, msg: questions.append(msg) or accept)
    state._run_glossary_action(state.edit_glossary_term)
    if accept:
        expected = {**original, target: "新訳"}
        del expected["Manual"]
        assert core.load_glossary(path) == expected
        variants = json.loads(before[1])
        variants.pop(target, None)
        assert core.load_json(sidecar, {}) == variants
        assert list(manual.rows.values()) == sorted((k, v) for k, v in expected.items() if k not in variants)
    else:
        assert (path.read_bytes(), sidecar.read_bytes()) == before
        assert (list(manual.rows.values()), list(state.auto_glossary_tree.rows.values())) == rows
    assert questions == [main.i18n.t("u4.overwrite_manual", source=target, old=original[target], target="新訳")]


@pytest.mark.parametrize("target", ["Manual", "Unused", "Phrase"])
def test_r1380_edit_without_collision(manual_and_auto, monkeypatch, target):
    state, path = manual_and_auto
    answers = iter([target, "新訳"])
    monkeypatch.setattr(main.simpledialog, "askstring", lambda *a, **kw: next(answers))
    monkeypatch.setattr(main.messagebox, "askyesno", lambda *a: pytest.fail("unexpected confirmation"))
    state._run_glossary_action(state.edit_glossary_term)
    assert core.load_glossary(path) == {target: "新訳", "Auto": "自動"}
    assert target not in core.load_json(core.glossary_variants_path(path), {})


@pytest.mark.parametrize("action", ["add_glossary_term", "edit_glossary_term"])
@pytest.mark.parametrize("failure", ["exception", "invalid"])
def test_r1380_failed_save(manual_and_auto, monkeypatch, action, failure):
    state, path = manual_and_auto
    sidecar = core.glossary_variants_path(path)
    before = path.read_bytes(), sidecar.read_bytes()
    original = core.load_glossary(path)
    answers = iter(["Auto", "新訳"])
    questions = []
    monkeypatch.setattr(main.simpledialog, "askstring", lambda *a, **kw: next(answers))
    monkeypatch.setattr(main.messagebox, "askyesno", lambda *a: questions.append(a) or True)
    save = state.save_glossary_ui

    def invalidate(*args, **kwargs):
        path.write_text("{broken")
        return save(*args, **kwargs)

    def fail(*args, **kwargs):
        raise OSError("save failed")

    with monkeypatch.context() as patch:
        if failure == "exception":
            patch.setattr(core, "save_glossary", fail)
            with pytest.raises(OSError, match="save failed"):
                state._run_glossary_action(getattr(state, action))
            assert path.read_bytes() == before[0]
        else:
            patch.setattr(state, "save_glossary_ui", invalidate)
            state._run_glossary_action(getattr(state, action))
            assert path.read_text() == "{broken"
            path.write_bytes(before[0])
    assert sidecar.read_bytes() == before[1]
    assert len(questions) == int(action == "edit_glossary_term")
    assert dict(state.glossary_tree.rows.values()) == {"Manual": "手動"}
    assert state._glossary_loaded_path == path.resolve()
    state._run_glossary_action(state.save_glossary_ui)
    assert core.load_glossary(path) == original
    assert sidecar.read_bytes() == before[1]


@pytest.mark.parametrize("action", ["add_glossary_term", "edit_glossary_term"])
@pytest.mark.parametrize("event", ["auto_glossary_done", "glossary_import_done"])
@pytest.mark.parametrize("filtered", [False, True])
def test_completion_during_glossary_dialog(manual_and_auto, monkeypatch, action, event, filtered):
    import queue

    state, path = manual_and_auto
    state.auto_glossary_kind_filter_vars["term"].set(not filtered)
    state.events = queue.Queue()
    state._closing = False
    state._set_llm_idle = state._set_glossary_import_busy = state.after = lambda *args: None
    state._refresh_operation_states = lambda: None
    state.auto_glossary_status_var = FakeVar()
    state._poll_events = main.App._poll_events.__get__(state)
    monkeypatch.setattr(main.messagebox, "showinfo", lambda *args: None)
    old_ids = state.glossary_tree.get_children()
    answers = iter(["New", "新訳"])

    def ask(*args, **kwargs):
        answer = next(answers)
        if answer == "新訳":
            result = core.save_auto_glossary_candidates(path, [
                {"source": "Added", "preferred": "追加", "term_kind": "term"}])
            state.events.put((event, result if event == "auto_glossary_done" else {"result": result}))
            state._poll_events()
            assert not set(old_ids).intersection(state.glossary_tree.get_children())
            visible = {row[0] for row in state.auto_glossary_tree.rows.values()}
            assert visible == ({"Phrase"} if filtered else {"Auto", "Added", "Phrase"})
        return answer

    monkeypatch.setattr(main.simpledialog, "askstring", ask)
    state._run_glossary_action(getattr(state, action))
    expected = {"Auto": "自動", "Added": "追加", "New": "新訳"}
    if action == "add_glossary_term":
        expected["Manual"] = "手動"
    assert core.load_glossary(path) == expected
    assert dict(state.glossary_tree.rows.values()) == {k: v for k, v in expected.items() if k in ("Manual", "New")}
    assert state._glossary_loaded_path == path.resolve()


@pytest.mark.parametrize("target", ["Manual", "New", "Alpha", "Zed"])
def test_glossary_edit_keeps_selected_row_and_order(manual_and_auto, monkeypatch, target):
    state, path = manual_and_auto
    original = {"Manual": "手動", "Alpha": "甲", "Zed": "乙", "Auto": "自動"}
    core.save_json(path, original)
    state.load_glossary_ui(silent=True)
    tree = state.glossary_tree
    tree.rows = dict(reversed(list(tree.rows.items())))
    selected = next(k for k, row in tree.rows.items() if row[0] == "Manual")
    tree.selection = lambda: (selected,) if selected in tree.rows else ()
    state.show_selected_glossary_note(tree)
    if target == "Manual":
        state.glossary_note_var.set(main.i18n.t("u4.selected_note", source=target, note="old note"))
    expected_rows = [(k, (target, "新訳") if k == selected else row)
                     for k, row in tree.rows.items() if k == selected or row[0] != target]
    answers = iter([target, "新訳"])
    monkeypatch.setattr(main.simpledialog, "askstring", lambda *a, **kw: next(answers))
    monkeypatch.setattr(main.messagebox, "askyesno", lambda *a: True)
    state._run_glossary_action(state.edit_glossary_term)
    del original["Manual"]
    assert core.load_glossary(path) == {**original, target: "新訳"}
    assert list(tree.rows.items()) == expected_rows
    assert tree.selection() == (selected,)
    assert state.glossary_note_var.get() == main.i18n.t(
        "u4.selected_note", source=target, note=main.i18n.t("u4.none"))
    assert state._glossary_loaded_path == path.resolve()


@pytest.mark.parametrize("target,expected", [("手動", ["手動", "別", "他"]), ("別", ["別", "他"])])
def test_r1411_rename_array(manual_and_auto, monkeypatch, target, expected):
    state, path = manual_and_auto
    core.save_json(path, {"Manual": ["手動", "別", "他"], "Auto": "自動"})
    state.load_glossary_ui(silent=True)
    answers = iter(["New", target])
    monkeypatch.setattr(main.simpledialog, "askstring", lambda *a, **kw: next(answers))
    state.edit_glossary_term()
    assert core.load_json(path, {}) == {"New": expected, "Auto": "自動"}


@pytest.mark.parametrize("damage", ["missing", "broken", "list"])
@pytest.mark.parametrize("action", ["add", "edit", "delete", "save"])
def test_r1411_unreadable_sidecar(manual_and_auto, ui, monkeypatch, damage, action):
    state, path = manual_and_auto
    side = core.glossary_variants_path(path)
    if damage == "missing":
        side.rename(path.with_suffix(".aside"))
    else:
        side.write_text("{" if damage == "broken" else "[]")
    before = path.read_bytes(), side.read_bytes() if side.exists() else None
    answers = iter(["Manual", "変更"])
    monkeypatch.setattr(main.simpledialog, "askstring", lambda *a, **kw: next(answers))
    getattr(main.App, action + "_glossary_" + ("ui" if action == "save" else "term"))(state)
    assert ui[1] and ui[1][-1][1] == main.i18n.t("u4.unreadable_glossary")
    assert (path.read_bytes(), side.read_bytes() if side.exists() else None) == before
    assert dict(state.glossary_tree.rows.values()) == {"Manual": "手動"}


@pytest.mark.parametrize("action", ["add", "edit", "delete", "rename", "save"])
def test_r1411_external_changes(manual_and_auto, monkeypatch, action):
    state, path = manual_and_auto
    core.save_json(path, {"Manual": "手動", "Other": "旧", "Auto": "自動", "Gone": "削除予定"})
    state.load_glossary_ui(silent=True)
    tree = state.glossary_tree
    tree.selection = lambda: tuple(k for k, v in tree.rows.items() if v[0] == "Manual")
    external = {"Manual": "外", "Other": ["変更", "別"], "Extra": "追加", "Auto": "更新"}
    core.save_json(path, external)
    answers = iter(["New" if action in ("rename", "add") else "Manual", "今回"])
    monkeypatch.setattr(main.simpledialog, "askstring", lambda *a, **kw: next(answers))
    if action == "delete":
        main.App.delete_glossary_term(state)
    elif action == "save":
        state.save_glossary_ui()
    elif action == "add":
        state.add_glossary_term()
    else:
        state.edit_glossary_term()
    if action in ("delete", "rename"):
        del external["Manual"]
    if action in ("rename", "edit", "add"):
        external["Manual" if action == "edit" else "New"] = "今回"
    assert core.load_json(path, {}) == external
    state.save_glossary_ui()
    assert core.load_json(path, {}) == external


def test_r1411_invalid_at_final_read(manual_and_auto, ui, monkeypatch):
    state, path = manual_and_auto
    save = core.save_glossary

    def invalidate(*args, **kwargs):
        path.write_text("{")
        return save(*args, **kwargs)

    monkeypatch.setattr(core, "save_glossary", invalidate)
    state.save_glossary_ui(manual_term=("Auto", "今回"))
    assert path.read_text() == "{"
    assert ui[1] and ui[1][-1][1] == main.i18n.t("u4.unreadable_glossary")
    assert "Auto" in core.load_json(core.glossary_variants_path(path), {})


@pytest.mark.parametrize("replacement", [None, "{", "[]", "null"])
def test_r1381_edit_after_external_removal_or_damage(manual_and_auto, ui, monkeypatch, replacement):
    state, path = manual_and_auto
    if replacement is None:
        path.rename(path.with_suffix(".aside"))
    else:
        path.write_text(replacement)
    answers = iter(["Manual", "更新"])
    monkeypatch.setattr(main.simpledialog, "askstring", lambda *a, **kw: next(answers))
    state.edit_glossary_term()
    if replacement is None:
        assert path.is_file()
        assert core.load_json(path, None) == {"Manual": "更新"}
        assert not ui[1]
    else:
        assert path.read_text() == replacement
        assert ui[1]


@pytest.mark.parametrize("method,cancel", [
    (method, step) for method in ("add_glossary_term", "edit_glossary_term", "save_current_profile")
    for step in (1, 2)
] + [("save_current_profile", "blank")])
def test_r1520_parent_and_cancel(manual_and_auto, monkeypatch, method, cancel):
    state, path = manual_and_auto
    before = path.read_bytes()
    state.model_profiles = {}
    saved = []
    for name in ("provider", "model", "batch", "workers", "preset", "profile"):
        setattr(state, name + "_var", FakeVar())
    state.refresh_profiles_ui = lambda: None
    monkeypatch.setattr(main, "_validate_endpoint_url_field", lambda *a, **kw: ("url", True))
    monkeypatch.setattr(main, "_save_model_profiles_safely", saved.append)
    parents = []

    def ask(*args, **kwargs):
        parents.append(kwargs.get("parent"))
        if cancel == "blank" and len(parents) == 2:
            return ""
        return None if len(parents) == cancel else "New"

    monkeypatch.setattr(main.simpledialog, "askstring", ask)
    getattr(main.App, method)(state)
    assert len(parents) == (2 if cancel == "blank" else cancel) and all(parent is state for parent in parents)
    assert path.read_bytes() == before
    if cancel == "blank":
        assert saved == [state.model_profiles]
        assert saved[0]["New"]["label"] == ""
    else:
        assert not saved and not state.model_profiles


@pytest.mark.parametrize("mode", ["auto", "merge", "replace"])
@pytest.mark.parametrize("damage", ["{", "[]", "null"])
def test_r1546_bad_import_sidecars(tmp_path, mode, damage):
    path = tmp_path / "terms.json"
    variants = core.glossary_variants_path(path)
    rules = core.glossary_notation_rules_path(path)
    for bad in ([variants] if mode == "auto" else [variants, rules]):
        for file in (path, variants, rules):
            file.write_text(damage if file == bad else "{ }")
        before = [file.read_bytes() for file in (path, variants, rules)]
        with pytest.raises(ValueError):
            if mode == "auto":
                core.save_auto_glossary_candidates(path, [])
            else:
                core.save_paratranz_import(path, core.classify_paratranz_glossary([]), mode)
        assert [file.read_bytes() for file in (path, variants, rules)] == before
