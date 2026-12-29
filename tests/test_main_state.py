from __future__ import annotations

import importlib
import json
import os
import tempfile
import queue
import zipfile
from pathlib import Path
from types import SimpleNamespace

import pytest

_data_root = Path(tempfile.mkdtemp(prefix="plt-main-test-"))
os.environ["PARADOX_TRANSLATOR_DATA_ROOT"] = str(_data_root)

main = importlib.import_module("main")


def test_relation_algorithm_change_invalidates_old_status_cache_generation():
    assert main.MOD_STATUS_CACHE_VERSION == 16
    assert main.core.TRANSLATION_RELATION_ALGORITHM_VERSION == 5
    assert main._translation_status_snapshot_is_current({"schema": 1}) is False
    assert main._translation_status_snapshot_is_current({
        "schema": 2,
        "mod_status_cache_version": 12,
        "relation_algorithm_version": 1,
    }) is False
    assert main._translation_status_snapshot_is_current({
        "schema": 2,
        "mod_status_cache_version": 16,
        "relation_algorithm_version": 3,
    }) is False  # v0.11.80 より前の照合の結果は使い回さない
    assert main._translation_status_snapshot_is_current({
        "schema": 2,
        "mod_status_cache_version": 16,
        "relation_algorithm_version": 4,
    }) is False
    assert main._translation_status_snapshot_is_current({
        "schema": 2,
        "mod_status_cache_version": 16,
        "relation_algorithm_version": 5,
    }) is True


def test_compact_translation_status_result_keeps_gap_identity_without_source_text():
    result = {
        "mod": "Example",
        "status": "欠損あり",
        "candidates": [{"key": "example_key", "source_origin": "english_only", "source": "x" * 10000}],
        "external_translation_gaps": [{"key": "external_key", "source": "y" * 10000}],
    }

    compact = main._compact_translation_status_result(result)

    assert compact["mod"] == "Example"
    assert "candidates" not in compact
    assert "external_translation_gaps" not in compact
    assert main._status_gap_rows(compact) == [{"key": "example_key", "source_origin": "english_only"}]
    assert main._status_gap_rows(compact, external=True) == [{"key": "external_key"}]
    assert len(str(compact)) < 500


def test_translation_status_save_writes_current_generation_and_compact_rows(monkeypatch):
    saved = []
    monkeypatch.setattr(main.core, "save_json", lambda path, payload: saved.append((path, payload)))
    state = SimpleNamespace(
        _translation_status_save_after_id=None,
        _translation_status_pending_reason="",
        mod_research_results=[{
            "path": "/mods/example",
            "mod": "Example",
            "candidates": [{"key": "missing", "source": "large source text"}],
            "external_translation_gaps": [],
        }],
        _restore_status_snapshot_cache=None,
        _restore_status_rows_cache=None,
        _json_safe_state=main.App._json_safe_state,
        _workspace_scalar=main.App._workspace_scalar,
        _save_shared_mod_state_cache=lambda reason: None,
    )

    main.App._save_translation_status_state(state, "test")

    payload = saved[0][1]
    assert payload["schema"] == main.TRANSLATION_STATUS_SNAPSHOT_SCHEMA
    assert payload["mod_status_cache_version"] == main.MOD_STATUS_CACHE_VERSION
    assert payload["relation_algorithm_version"] == main.core.TRANSLATION_RELATION_ALGORITHM_VERSION
    assert main._translation_status_snapshot_is_current(payload)
    assert main._status_gap_rows(payload["results"][0]) == [{"key": "missing"}]
    assert payload["search"] == ""


class FakeVar:
    def __init__(self, value=""):
        self.value = value

    def get(self):
        return self.value

    def set(self, value):
        self.value = value


class FakeStatusTree:
    def __init__(self):
        self.rows = {}
        self.selected = ()

    def get_children(self):
        return tuple(self.rows)

    def delete(self, iid):
        self.rows.pop(iid, None)

    def insert(self, parent, position, iid, values, tags=()):
        self.rows[iid] = {"values": values, "tags": tags}

    def selection(self):
        return self.selected

    def item(self, iid, option):
        return self.rows[iid][option]


class FakeDiscoveryTree:
    def __init__(self, selected=()):
        self.selected=tuple(selected)

    def selection(self):
        return self.selected


def test_mod_status_empty_row_distinguishes_search_from_no_scan_results():
    assert main._mod_status_empty_row("reali", 87)[:2] == (
        "検索結果なし", "検索条件「reali」に一致するModはありません"
    )
    assert main._mod_status_empty_row("", 0)[:2] == (
        "調査結果なし", "翻訳状況の調査結果がありません"
    )


def test_mod_status_tree_shows_non_operable_no_match_row():
    details = []
    actions = []
    state = SimpleNamespace(
        mod_status_tree=FakeStatusTree(),
        mod_status_search_var=FakeVar("reali"),
        mod_status_search_result_var=FakeVar(),
        mod_research_results=[{"mod": "More Bookmarks+", "status": "翻訳なし", "path": "/mods/bookmarks"}],
        _mod_status_matches_query=lambda result, query: main.App._mod_status_matches_query(state, result, query),
        _set_mod_status_selection_actions_enabled=lambda enabled: actions.append(enabled),
        _set_mod_status_detail_text=lambda text: details.append(text),
    )

    main.App._populate_mod_status_tree(state)

    assert tuple(state.mod_status_tree.rows) == (main.MOD_STATUS_EMPTY_IID,)
    row = state.mod_status_tree.rows[main.MOD_STATUS_EMPTY_IID]
    assert row["values"][0] == "検索結果なし"
    assert row["tags"] == ("empty",)
    assert state.mod_status_search_result_var.get() == "0件 / 全1件"
    assert actions[-1] is False
    assert "［解除］" in details[-1]

    state.mod_status_tree.selected = (main.MOD_STATUS_EMPTY_IID,)
    assert main.App._selected_mod_status_results(state) == []


def test_mod_status_game_filter_unions_selected_locations_of_same_game():
    state=SimpleNamespace(
        mod_research_results=[
            {"mod":"CK3 Workshop Mod","game":"Crusader Kings III"},
            {"mod":"CK3 Local Mod","game":"Crusader Kings III"},
            {"mod":"HOI4 Mod","game":"Hearts of Iron IV"},
        ],
        detected_mod_locations=[
            {"game":"Crusader Kings III","kind":"Steam Workshop"},
            {"game":"Crusader Kings III","kind":"ローカルMod"},
        ],
        discovered_mod_tree=FakeDiscoveryTree(("loc_0",)),
    )

    rows,games=main.App._game_filtered_mod_status_results(state)

    assert games == ["Crusader Kings III"]
    assert [row["mod"] for row in rows] == ["CK3 Workshop Mod","CK3 Local Mod"]


def test_mod_status_tree_explains_selected_game_without_results():
    details=[]
    state=SimpleNamespace(
        mod_status_tree=FakeStatusTree(), mod_status_search_var=FakeVar(""), mod_status_search_result_var=FakeVar(),
        mod_status_game_filter_var=FakeVar(),
        mod_research_results=[{"mod":"HOI4 Mod","game":"Hearts of Iron IV"}],
        detected_mod_locations=[{"game":"Crusader Kings III"}], discovered_mod_tree=FakeDiscoveryTree(("loc_0",)),
        _mod_status_matches_query=lambda result,query: True,
        _set_mod_status_selection_actions_enabled=lambda enabled: None,
        _set_mod_status_detail_text=lambda text: details.append(text),
    )

    main.App._populate_mod_status_tree(state)

    row=state.mod_status_tree.rows[main.MOD_STATUS_EMPTY_IID]
    assert row["values"][0] == "表示対象なし"
    assert "Crusader Kings III" in row["values"][1]
    assert "Crusader Kings III" in details[-1]


def test_qa_diff_language_bulk_selection():
    pairs=[{"lang":"english","source":"a"},{"lang":"simp_chinese","source":"b"},{"lang":"english","source":"c"}]
    assert [p["source"] for p in main._qa_diff_pairs_for_language(pairs,"english")] == ["a","c"]
    assert [p["source"] for p in main._qa_diff_pairs_for_language(pairs,"simp_chinese")] == ["b"]


def test_qa_auto_repair_button_gate_requires_repairable_error():
    warning=[{"issues":[{"severity":"warning","repairable":False}]}]
    notice=[{"issues":[{"severity":"notice","repairable":False}]}]
    error=[{"issues":[{"severity":"error","repairable":True}]}]
    assert main._qa_contexts_have_repairable_errors([]) is False
    assert main._qa_contexts_have_repairable_errors(warning) is False
    assert main._qa_contexts_have_repairable_errors(notice) is False
    assert main._qa_contexts_have_repairable_errors(error) is True


def test_qa_severity_group_keeps_notice_separate_from_warning():
    assert main._qa_severity_group([{"severity":"notice"}]) == "notice"
    assert main._qa_severity_group([{"severity":"notice"},{"severity":"warning"}]) == "warning"
    assert main._qa_severity_group([{"severity":"notice"},{"severity":"error"}]) == "error"


def test_lm_studio_connection_refused_uses_large_local_startup_warning():
    info=main._llm_connection_alert_content(
        "LM Studio","http://localhost:1234/v1","qwen/test",
        "<urlopen error [Errno 61] Connection refused>")

    assert info["heading"] == "LLMと接続できません"
    assert info["category"] == "local_unavailable"
    assert "LM Studioが起動していない" in info["message"]
    assert "Local Serverが開始されていない" in info["message"]
    assert "http://localhost:1234/v1" in info["message"]


def test_cloud_authentication_error_does_not_claim_local_server_is_stopped():
    info=main._llm_connection_alert_content(
        "OpenAI","https://api.openai.com/v1","gpt-test","HTTP Error 401: Unauthorized")

    assert info["category"] == "authentication"
    assert "API認証に失敗" in info["message"]
    assert "起動していない" not in info["message"]


def test_connected_local_server_without_loaded_model_uses_configuration_warning():
    info=main._llm_connection_alert_content(
        "LM Studio","http://localhost:1234/v1","qwen/test",
        "接続には成功しましたが、読み込み済みのモデルがありません")

    assert info["category"] == "configuration"
    assert "モデル名と接続先" in info["message"]


def test_thinking_only_model_shows_unusable_model_warning():
    warning=main.core.thinking_only_model_warning("LM Studio","http://localhost:1234/v1","deepseek/deepseek-r1-0528-qwen3-8b")
    info=main._llm_connection_alert_content("LM Studio","http://localhost:1234/v1","deepseek/deepseek-r1-0528-qwen3-8b",warning)

    assert info["category"] == "thinking_model"
    assert info["title"] == "このモデルは使用できません"
    assert "instruct版" in info["message"]
    assert "起動していない" not in info["message"]


def test_embedding_only_model_shows_unusable_model_warning():
    warning=main.core.embedding_only_model_warning("LM Studio","http://localhost:1234/v1","text-embedding-nomic-embed-text-v1.5")
    info=main._llm_connection_alert_content("LM Studio","http://localhost:1234/v1","text-embedding-nomic-embed-text-v1.5",warning)

    assert info["category"] == "embedding_model"
    assert info["title"] == "このモデルは使用できません"
    assert "起動していない" not in info["message"]


def test_preflight_stops_before_start_when_model_is_embedding_only(monkeypatch):
    monkeypatch.setattr(main.core,"list_models",lambda *_args,**_kwargs:["nomic-embed-text:latest"])
    events=queue.Queue()
    var=SimpleNamespace(set=lambda _value:None)
    state=SimpleNamespace(
        _closing=False,events=events,connection_var=var,llm_status_var=var,llm_detail_var=var,
        _refresh_operation_states=lambda:None,
        _llm_preflight_request={"provider":"Ollama","url":"http://localhost:11434",
                                "model":"nomic-embed-text:latest","api_key":""},
    )

    main.App._launch_llm_preflight(state)
    state.llm_preflight_thread.join(timeout=10)

    kind,payload=events.get_nowait()
    assert kind == "llm_preflight_error"
    assert main.core.EMBEDDING_ONLY_MARKER in payload["error"]


def test_only_connection_class_errors_trigger_runtime_connection_popup():
    assert main._is_llm_connection_alert_error("Connection refused") is True
    assert main._is_llm_connection_alert_error("HTTP Error 401: Unauthorized") is True
    assert main._is_llm_connection_alert_error("LLMから空の応答が返されました") is False


def test_normal_translation_waits_for_preflight_before_creating_output():
    calls=[]
    state=SimpleNamespace(
        _closing=False,worker=None,queue_items=[{"input":"/mods/example/localization"}],
        _begin_llm_preflight=lambda context,callback:calls.append((context,callback)),
        _ensure_isolated_item_output=lambda *_args,**_kwargs:calls.append("output-created"),
    )

    main.App._start_normal_selected(state,[0])

    assert calls and calls[0][0] == "通常翻訳"
    assert "output-created" not in calls


def test_successful_preflight_runs_original_operation_on_gui_queue():
    calls=[]
    class Var:
        def set(self,value): calls.append(("connection",value))
    callback=lambda:calls.append("started")
    request={"token":"token-1","callback":callback,"provider":"LM Studio",
             "url":"http://localhost:1234/v1","model":"qwen/test","api_key":""}
    state=SimpleNamespace(
        _llm_preflight_request=request,llm_preflight_thread=object(),_llm_connection_alert_key="old",
        _closing=False,connection_var=Var(),
        _close_llm_connection_alert=lambda **_kwargs:calls.append("closed"),
        _set_llm_idle=lambda *_args:calls.append("idle"),
        _refresh_operation_states=lambda:calls.append("refreshed"),
        after_idle=lambda fn:fn(),
    )

    main.App._apply_llm_preflight_done(state,{"token":"token-1","models":["qwen/test"]})

    assert "started" in calls
    assert state.llm_preflight_thread is None
    assert state._llm_preflight_request is None


def test_effective_stale_same_path_translation_is_preferred_for_overwrite():
    conflicts=[
        {"mod":"Earlier Translation","effective":False,"stale_translation_candidate":True},
        {"mod":"Unified Japanese Localization","effective":True,"stale_translation_candidate":True},
    ]
    state=SimpleNamespace(_source_overwrite_path_conflicts=lambda _item:conflicts)

    preferred,returned=main.App._preferred_later_translation_conflict(state,{})

    assert preferred["mod"]=="Unified Japanese Localization"
    assert returned==conflicts


def test_full_stale_translation_overwrite_replaces_masking_file_and_invalidates_cache(tmp_path):
    source=tmp_path/"Source"; output=tmp_path/"Output"; translation=tmp_path/"Translation"
    source_file=source/"localization"/"english"/"autoedu_l_english.yml"
    generated=output/"japanese"/"autoedu_l_japanese.yml"
    masking=translation/"localization"/"japanese"/"autoedu_l_japanese.yml"
    for path,text in (
        (source/"descriptor.mod",'name="Automatic Education"\n'),
        (source_file,'l_english:\n shared:0 "Shared"\n new_key:0 "New"\n'),
        (translation/"descriptor.mod",'name="Unified Japanese Localization"\n'),
        (generated,'l_japanese:\n shared:0 "新訳"\n new_key:0 "新規"\n'),
        (masking,'l_japanese:\n shared:0 "旧訳"\n'),
    ):
        path.parent.mkdir(parents=True,exist_ok=True); path.write_text(text,encoding="utf-8")
    invalidated=[]; backup=tmp_path/"backup"; backup.mkdir()
    state=SimpleNamespace(
        _generated_japanese_files=lambda _root:[generated],
        _create_full_localization_snapshot=lambda *_args,**_kwargs:(backup,{}),
        _invalidate_mod_status_cache_paths=lambda paths:invalidated.extend(paths),
    )
    item={"output":str(output),"mod_root":str(source),"mod_name":"Automatic Education"}
    conflict={"path":str(translation),"localization":str(translation/"localization"),
              "mod":"Unified Japanese Localization","shared_keys":1,"source_only_keys":1}

    ok,reason=main.App._perform_full_translation_mod_overwrite(
        state,item,conflict,confirm=False,notify=False)

    assert ok is True and "後順位日本語化Mod更新" in reason
    assert main.core.parse_localization_file(masking)[1]["shared"]=="新訳"
    assert main.core.parse_localization_file(masking)[1]["new_key"]=="新規"
    assert invalidated==[translation]


def test_qa_log_payload_has_diagnostics_without_localization_text():
    contexts=[{
        "source_path":Path("/mods/example/localization/english/example_l_english.yml"),
        "target_path":Path("/mods/example/localization/japanese/example_l_japanese.yml"),
        "lang":"english",
        "source_entries":{"example_key":"SECRET SOURCE TEXT"},
        "target_entries":{"example_key":"SECRET TARGET TEXT"},
        "issues":[{"key":"example_key","type":"placeholder_mismatch","severity":"error","message":"SECRET ISSUE TEXT",
                   "rule_id":"QA-TOKEN-TEST","repairable":True,"recommended_action":"再翻訳",
                   "source_line":2,"target_line":3,"expected_tokens":["$A$"],"actual_tokens":[]}],
    }]
    failures=[{"source_file":"bad.yml","target_file":"bad_ja.yml","source_language":"english","stage":"source_read",
               "error_type":"UnicodeError","message":"decode failed","action":"スキップして継続"}]

    payload=main._build_qa_log_payload(contexts,failures,generated_at="2026-08-24T15:00:00",app_version="0.11.68")
    encoded=json.dumps(payload,ensure_ascii=False)

    assert payload["summary"] == {"files":2,"completed_files":1,"failed_files":1,"issues":1,"errors":1,"warnings":0,"notices":0,"repairable_errors":1}
    assert payload["schema"] == 2
    issue=payload["files"][0]["issues"][0]
    assert issue["rule_id"] == "QA-TOKEN-TEST"
    assert issue["repairable"] is True
    assert issue["source_line"] == 2 and issue["target_line"] == 3
    assert issue["expected_tokens"] == ["$A$"] and issue["actual_tokens"] == []
    assert payload["failures"][0]["stage"] == "source_read"
    assert "SECRET SOURCE TEXT" not in encoded
    assert "SECRET TARGET TEXT" not in encoded
    assert "SECRET ISSUE TEXT" not in encoded


def test_qa_log_payload_counts_notice_separately():
    contexts=[{
        "source_path":Path("/mods/example/localization/simp_chinese/names.yml"),
        "target_path":Path("/mods/example/localization/japanese/names.yml"),
        "lang":"simp_chinese", "source_entries":{"name_zhang":"張"},
        "target_entries":{"name_zhang":"張"},
        "issues":[{"key":"name_zhang","type":"proper_noun_untranslated","severity":"notice",
                   "rule_id":"QA-PROPER-NOUN-001","repairable":False,
                   "recommended_action":"固有名詞として適切か確認"}],
    }]

    payload=main._build_qa_log_payload(contexts,[])

    assert payload["summary"]["errors"] == 0
    assert payload["summary"]["warnings"] == 0
    assert payload["summary"]["notices"] == 1
    assert payload["files"][0]["notices"] == 1


def test_qa_log_payload_includes_auto_repair_diagnostics():
    repair={"backup_dir":"/backup/run","summary":{"initial_errors":2,"final_errors":0},
            "files":[{"source_file":"source.yml","target_file":"target.yml","source_language":"english",
                      "initial_errors":2,"final_errors":0,"repaired":2,"repair_attempts":1,
                      "backup":"/backup/run/target.yml","rolled_back":False,
                      "events":[{"key":"key_a","action":"retranslate","result":"updated"}]}],"failures":[]}
    payload=main._build_qa_log_payload([],[],repair_result=repair)
    assert payload["auto_repair"]["backup_dir"] == "/backup/run"
    assert payload["auto_repair"]["files"][0]["repaired"] == 2
    assert payload["auto_repair"]["files"][0]["events"][0]["result"] == "updated"


def test_qa_log_button_is_disabled_without_results_and_enabled_with_results():
    widget=FakeWidget(); state=SimpleNamespace(review_export_log_btn=widget)
    main.App._set_review_qa_log_enabled(state,False)
    assert widget.state_value == "disabled"
    main.App._set_review_qa_log_enabled(state,True)
    assert widget.state_value == "normal"


def test_qa_log_is_written_only_by_export_action(monkeypatch):
    saved=[]; notices=[]
    monkeypatch.setattr(main.core,"save_json",lambda path,payload: saved.append((path,payload)))
    monkeypatch.setattr(main.messagebox,"showinfo",lambda title,message: notices.append(message))
    state=SimpleNamespace(
        review_last_qa_contexts=[{"source_path":"source.yml","target_path":"target.yml","lang":"english",
                                  "source_entries":{"key":"source"},"target_entries":{"key":"target"},"issues":[]}],
        review_last_qa_errors=[],
    )

    assert saved == []
    main.App.export_review_qa_log(state)

    assert len(saved) == 1
    assert saved[0][0].name.startswith("qa_report_")
    assert saved[0][1]["summary"]["completed_files"] == 1
    assert notices and "QAログを書き出しました" in notices[0]


def test_log_category_mapping_covers_each_global_log_type():
    assert main._log_category_for_name("qa_report_20260824.json") == "qa"
    assert main._log_category_for_name("errors_20260824.log") == "error"
    assert main._log_category_for_name("fatal_20260824.log") == "error"
    assert main._log_category_for_name("translation_mod_judgement_20260824.txt") == "judgement"
    assert main._log_category_for_name("ParadoxLocalizationTranslator_diagnostics_20260824.zip") == "diagnostic"
    assert main._log_category_for_name("unattended_translation_20260824.json") == "unattended"
    assert main._log_category_for_name("resume_history.jsonl") == "system"
    assert main._log_category_for_name("unrelated.txt") is None


def test_existing_logs_are_moved_by_category_without_overwrite(tmp_path):
    root=tmp_path/"ログ"; root.mkdir()
    (root/"qa_report_1.json").write_text("new",encoding="utf-8")
    (root/"errors_1.log").write_text("error",encoding="utf-8")
    (root/"resume_history.jsonl").write_text("history",encoding="utf-8")
    (root/"keep.txt").write_text("keep",encoding="utf-8")
    dirs=main._log_category_dirs(root); dirs["qa"].mkdir(parents=True)
    (dirs["qa"]/"qa_report_1.json").write_text("existing",encoding="utf-8")
    native=root/"native_crash_reports"; native.mkdir(); (native/"sample.ips").write_text("crash",encoding="utf-8")

    result=main._organize_existing_logs(root)

    assert result["errors"] == []
    assert (dirs["qa"]/"qa_report_1.json").read_text(encoding="utf-8") == "existing"
    assert (dirs["qa"]/"qa_report_1_migrated_1.json").read_text(encoding="utf-8") == "new"
    assert (dirs["error"]/"errors_1.log").exists()
    assert (dirs["error"]/"native_crash_reports"/"sample.ips").exists()
    assert (dirs["system"]/"resume_history.jsonl").exists()
    assert (root/"keep.txt").exists()
    assert not (root/"qa_report_1.json").exists()


def test_diagnostics_collects_category_logs_but_not_previous_diagnostic_zips(tmp_path):
    root=tmp_path/"ログ"; dirs=main._log_category_dirs(root)
    for directory in dirs.values(): directory.mkdir(parents=True,exist_ok=True)
    qa=dirs["qa"]/"qa.json"; qa.write_text("{}",encoding="utf-8")
    err=dirs["error"]/"errors.log"; err.write_text("error",encoding="utf-8")
    old_zip=dirs["diagnostic"]/"old.zip"; old_zip.write_bytes(b"zip")

    files=main._diagnostic_log_files(root)

    assert qa in files and err in files
    assert old_zip not in files


def test_diff_bulk_translation_deduplicates_same_target_key():
    contexts=[{"target_path":"/tmp/ja.yml"},{"target_path":"/tmp/ja.yml"},{"target_path":"/tmp/other.yml"}]
    tasks=[(0,"same"),(1,"same"),(2,"same"),(1,"unique")]
    assert main._dedupe_diff_translation_tasks(contexts,tasks) == [(0,"same"),(2,"same"),(1,"unique")]


def test_translation_status_save_schedule_coalesces_rapid_updates():
    callbacks = {}
    cancelled = []
    saved = []

    def after(delay, callback):
        token = f"after-{len(callbacks) + 1}"
        callbacks[token] = callback
        return token

    state = SimpleNamespace(
        _translation_status_save_after_id=None,
        _translation_status_pending_reason="",
        after=after,
        after_cancel=lambda token: cancelled.append(token),
        _save_translation_status_state=lambda reason: saved.append(reason),
    )

    main.App._schedule_translation_status_state_save(state, "first", 750)
    first_token = state._translation_status_save_after_id
    main.App._schedule_translation_status_state_save(state, "latest", 750)
    latest_token = state._translation_status_save_after_id
    callbacks[latest_token]()

    assert cancelled == [first_token]
    assert saved == ["latest"]
    assert state._translation_status_save_after_id is None


class FakeThread:
    def __init__(self, alive):
        self.alive = alive

    def is_alive(self):
        return self.alive


class FakeController:
    def __init__(self, stopping=False):
        self.stop_event = SimpleNamespace(is_set=lambda: stopping)


class FakeWidget:
    def __init__(self):
        self.state_value = None

    def configure(self, **kwargs):
        if "state" in kwargs:
            self.state_value = kwargs["state"]

    config = configure


def _state(**overrides):
    values = {
        "_closing": False,
        "worker": None,
        "chinese_worker": None,
        "differential_prepare_thread": None,
        "_differential_prepare_mode": None,
        "bulk_overwrite_thread": None,
        "_bulk_overwrite_queue_kind": None,
        "single_overwrite_thread": None,
        "data_root_move_thread": None,
        "backup_restore_operation_thread": None,
        "diagnostic_thread": None,
        "_thread_is_active": main.App._thread_is_active,
        "_operation_pending": main.App._operation_pending,
    }
    values.update(overrides)
    return SimpleNamespace(**values)


def test_normal_queue_locks_while_translation_is_running():
    state = _state(worker=FakeThread(True))
    assert main.App._normal_queue_locked(state)


def test_normal_queue_stays_locked_until_completion_event_is_applied():
    state = _state(worker=FakeThread(False))
    assert main.App._normal_queue_locked(state)


def test_chinese_queue_locks_during_shared_restore():
    state = _state(backup_restore_operation_thread=FakeThread(True))
    assert main.App._chinese_queue_locked(state)


def test_busy_ui_greys_out_conflicting_normal_controls():
    state = _state(worker=FakeThread(True))
    state._normal_queue_locked = lambda: main.App._normal_queue_locked(state)
    state._chinese_queue_locked = lambda: main.App._chinese_queue_locked(state)
    state._active_file_operation_names = lambda: ["通常翻訳"]
    state._set_control_group_state = main.App._set_control_group_state
    state._normal_queue_controls = [FakeWidget()]
    state._chinese_queue_controls = [FakeWidget()]
    state._cross_queue_controls = [FakeWidget()]
    state._data_root_controls = [FakeWidget()]
    state.start_btn = FakeWidget(); state.pause_btn = FakeWidget(); state.stop_btn = FakeWidget()
    state.chinese_start_btn = FakeWidget(); state.chinese_pause_btn = FakeWidget(); state.chinese_stop_btn = FakeWidget()
    state.controller = FakeController(False); state.chinese_controller = None

    main.App._refresh_operation_states(state)

    assert state._normal_queue_controls[0].state_value == "disabled"
    assert state._cross_queue_controls[0].state_value == "disabled"
    assert state._data_root_controls[0].state_value == "disabled"
    assert state.start_btn.state_value == "disabled"
    assert state.pause_btn.state_value == "normal"
    assert state.stop_btn.state_value == "normal"
    assert state._chinese_queue_controls[0].state_value == "normal"


def test_translation_stop_keeps_priority_over_qa_repair_controller():
    calls=[]
    state=SimpleNamespace(
        controller=object(),worker=FakeThread(True),save_and_stop=lambda:calls.append("normal"),
        chinese_controller=None,chinese_worker=None,qa_repair_controller=SimpleNamespace(request_stop=lambda save=False:calls.append("qa")),
        qa_repair_thread=FakeThread(True),benchmark_controller=None,diff_controller=None,proofread_controller=None,
    )

    main.App.stop_current_llm(state)

    assert calls == ["normal"]


def test_translation_stop_routes_to_dedicated_qa_controller_when_qa_is_active():
    calls=[]
    class Var:
        def set(self,value): calls.append(value)
    controller=SimpleNamespace(request_stop=lambda save=False:calls.append(("qa_stop",save)))
    state=SimpleNamespace(
        controller=None,worker=None,chinese_controller=None,chinese_worker=None,
        qa_repair_controller=controller,qa_repair_thread=FakeThread(True),
        benchmark_controller=None,diff_controller=None,proofread_controller=None,
        llm_status_var=Var(),llm_detail_var=Var(),llm_stop_btn=FakeWidget(),
    )

    main.App.stop_current_llm(state)

    assert ("qa_stop",False) in calls
    assert state.llm_stop_btn.state_value == "disabled"


def test_forced_exit_does_not_write_clean_marker(monkeypatch):
    calls = []
    monkeypatch.setattr(main, "_mark_runtime_clean_exit", lambda: calls.append("clean"))
    monkeypatch.setattr(main, "record_error", lambda *args, **kwargs: None)
    state = SimpleNamespace(_fatal_log_handle=None, destroy=lambda: calls.append("destroy"), _save_exit_state=lambda: calls.append("save"))

    main.App._finalize_app_exit(state, force=True)

    assert calls == ["destroy"]


def test_clean_exit_saves_then_writes_clean_marker(monkeypatch):
    calls = []
    monkeypatch.setattr(main, "_mark_runtime_clean_exit", lambda: calls.append("clean"))
    state = SimpleNamespace(_fatal_log_handle=None, destroy=lambda: calls.append("destroy"), _save_exit_state=lambda: calls.append("save"))

    main.App._finalize_app_exit(state, force=False)

    assert calls == ["save", "clean", "destroy"]


def test_malformed_persistent_json_is_quarantined(tmp_path, monkeypatch):
    monkeypatch.setattr(main, "LOG_ROOT", tmp_path / "logs")
    broken = tmp_path / "workspace_state.json"
    broken.write_text("{broken", encoding="utf-8")

    assert main.load_persistent_json(broken, {"safe": True}, "テスト") == {"safe": True}
    assert not broken.exists()
    assert list(tmp_path.glob("workspace_state.json.corrupt_*"))


class RuntimeController:
    def __init__(self):
        self.settings = {"batch_size": 60, "workers": 2}

    def get_runtime_settings(self):
        return dict(self.settings)

    def update_runtime_settings(self, **settings):
        self.settings.update(settings)


def test_queue_continues_then_retries_only_failed_item(tmp_path, monkeypatch):
    calls = []
    outcomes = {"mod-a": [RuntimeError("broken file"), {"processed": 1, "jobs": 0, "failed": 0, "skipped": 0}],
                "mod-b": [{"processed": 1, "jobs": 0, "failed": 0, "skipped": 0}]}

    def fake_run(input_path, output_path, **kwargs):
        name = Path(input_path).name
        calls.append(name)
        result = outcomes[name].pop(0)
        if isinstance(result, Exception):
            raise result
        return {**result, "interrupted": False, "encoding_recoveries": [],
                "error_report": str(Path(output_path) / "translation_error_report.json")}

    monkeypatch.setattr(main.core, "run_translation", fake_run)
    monkeypatch.setattr(main, "record_error", lambda *args, **kwargs: None)
    items = [
        {"input": str(tmp_path / "mod-a"), "output": str(tmp_path / "out-a"), "mod_name": "A", "queue_item_id": "a"},
        {"input": str(tmp_path / "mod-b"), "output": str(tmp_path / "out-b"), "mod_name": "B", "queue_item_id": "b"},
    ]
    saved = []
    state = SimpleNamespace(
        queue_items=items, _active_normal_item_ids=["a", "b"], controller=RuntimeController(),
        events=queue.SimpleQueue(), current_queue_index=0,
        translation_start_settings={"batch": 60, "workers": 2},
        _checkpoint=lambda payload: saved.append(("checkpoint", payload)),
        _ensure_item_cache=lambda item: str(tmp_path / f"{item['queue_item_id']}.json"),
        _register_cache_job=lambda item: None,
        _item_has_remaining_translation_gap=lambda item: False,
        _write_session_file=lambda **kwargs: saved.append(("session", kwargs)),
    )

    main.App._queue_worker(state)

    events = []
    while not state.events.empty():
        events.append(state.events.get())
    done = next(payload for kind, payload in events if kind == "done")
    assert calls == ["mod-a", "mod-b", "mod-a"]
    assert [item["status"] for item in items] == ["完了", "完了"]
    assert done["recovered_items"] == 1
    assert done["unresolved_items"] == 0
    assert state.controller.settings == {"batch_size": 60, "workers": 2}


@pytest.mark.parametrize(
    ("busy_attr", "busy_value"),
    [
        ("worker", FakeThread(True)),
        ("chinese_worker", FakeThread(True)),
        ("diagnostic_thread", FakeThread(True)),
        ("backup_restore_operation_thread", FakeThread(True)),
        ("single_overwrite_thread", FakeThread(True)),
        ("bulk_overwrite_thread", FakeThread(True)),
        ("data_root_move_thread", FakeThread(True)),
        ("_closing", True),
    ],
)
def test_data_root_change_is_disabled_during_active_operations_and_reenabled_when_idle(busy_attr, busy_value):
    """INV-57: 翻訳・診断・復元・上書き等の処理中は保存場所の変更をグレーアウトし、完了後に戻す。"""
    state = _state(
        glossary_import_thread=None,
        qa_repair_thread=None,
        llm_preflight_thread=None,
        **{busy_attr: busy_value},
    )
    state._normal_queue_locked = lambda: main.App._normal_queue_locked(state)
    state._chinese_queue_locked = lambda: main.App._chinese_queue_locked(state)
    state._active_file_operation_names = lambda: main.App._active_file_operation_names(state)
    state._set_control_group_state = main.App._set_control_group_state
    state._normal_queue_controls = []
    state._chinese_queue_controls = []
    state._cross_queue_controls = []
    state._data_root_controls = [FakeWidget()]
    state.controller = None
    state.chinese_controller = None

    main.App._refresh_operation_states(state)
    assert state._data_root_controls[0].state_value == "disabled"

    setattr(state, busy_attr, False if busy_attr == "_closing" else None)
    main.App._refresh_operation_states(state)
    assert state._data_root_controls[0].state_value == "normal"


def test_each_mod_and_translation_job_gets_isolated_cache_without_mixing(tmp_path, monkeypatch):
    """INV-52: Mod ごと・翻訳ジョブごとにキャッシュを分け、実の _queue_worker 経路でも訳が混ざらない。"""
    cache_root = tmp_path / "cache"
    monkeypatch.setattr(main, "CACHE_ROOT", cache_root)
    monkeypatch.setattr(main, "BACKUP_ROOT", tmp_path / "backup")
    monkeypatch.setattr(main, "UNATTENDED_LOG_ROOT", tmp_path / "unattended_first")
    monkeypatch.setattr(main, "record_error", lambda *args, **kwargs: None)

    mod_a = tmp_path / "ModA" / "events_l_english.yml"
    mod_b = tmp_path / "ModB" / "events_l_english.yml"
    for path in (mod_a, mod_b):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text('l_english:\n shared_line:0 "Open the royal gate"\n', encoding="utf-8-sig")

    state = SimpleNamespace(
        queue_items=[],
        current_queue_index=-1,
        events=queue.SimpleQueue(),
        controller=main.core.TranslationController(),
        target_lang_var=FakeVar("japanese"),
        translation_start_settings={
            "model": "test-model", "url": "http://localhost:11434",
            "workers": 1, "batch": 40, "repair": True, "autoqa": False,
            "provider": "Ollama", "api_key": "", "preset": "CK3",
            "normalize_spacing": True, "extra_rules": "",
        },
        _normal_queue_locked=lambda: False,
        _refresh_queue_tree=lambda: None,
        _save_workspace_state=lambda _reason: None,
        _checkpoint=lambda _payload: None,
        _register_cache_job=lambda _item: None,
        _item_has_remaining_translation_gap=lambda _item: False,
        _write_session_file=lambda **_kwargs: None,
    )
    state._safe_job_name = lambda p: main.App._safe_job_name(state, p)
    state._new_cache_path = lambda p: main.App._new_cache_path(state, p)
    state._ensure_item_cache = lambda item: main.App._ensure_item_cache(state, item)
    state._default_output = lambda p, _lang: tmp_path / "out" / f"{p.parent.name}_{len(state.queue_items)}"

    main.App._append_queue(state, mod_a)
    main.App._append_queue(state, mod_b)
    main.App._append_queue(state, mod_a)

    item_a1, item_b, item_a2 = state.queue_items
    expected_caches = [Path(item["cache"]).resolve() for item in (item_a1, item_b, item_a2)]
    assert len(set(expected_caches)) == 3
    assert len({path.parent for path in expected_caches}) == 3
    assert all(path.parent.parent == cache_root.resolve() for path in expected_caches)

    orig_run_translation = main.core.run_translation
    passed_caches = []

    def spy_run_translation(input_path, output_path, **kwargs):
        passed_caches.append(Path(kwargs["cache_path"]).resolve())
        return orig_run_translation(input_path, output_path, **kwargs)

    monkeypatch.setattr(main.core, "run_translation", spy_run_translation)

    replies = iter(["王門を開く（ModA初回）", "王門を開く（ModB独立）", "王門を開く（ModA別ジョブ）"])
    llm_calls = []

    def fake_translate_batch(_url, _model, jobs, *_args, **_kwargs):
        reply = next(replies)
        llm_calls.append(([job["key"] for job in jobs], reply))
        return [reply for _ in jobs]

    monkeypatch.setattr(main.core, "translate_batch", fake_translate_batch)

    state._active_normal_item_ids = [item["queue_item_id"] for item in state.queue_items]
    main.App._queue_worker(state)

    assert passed_caches == expected_caches
    assert len(set(passed_caches)) == 3
    assert len(llm_calls) == 3
    assert [item["status"] for item in state.queue_items] == [main.status_value("done")] * 3

    # 2回目は別出力先へ _queue_worker を通し、LLM を呼ばず各ジョブ固有のキャッシュ訳だけが返ることを確認する。
    passed_caches.clear()
    rerun_llm_calls = []
    monkeypatch.setattr(main, "UNATTENDED_LOG_ROOT", tmp_path / "unattended_rerun")

    def fail_if_called(_url, _model, jobs, *_args, **_kwargs):
        rerun_llm_calls.append([job["key"] for job in jobs])
        raise AssertionError("キャッシュ再利用時に LLM が呼ばれました")

    monkeypatch.setattr(main.core, "translate_batch", fail_if_called)

    for idx, item in enumerate(state.queue_items):
        item["output"] = str(tmp_path / "rerun" / f"job_{idx}")

    state._active_normal_item_ids = [item["queue_item_id"] for item in state.queue_items]
    main.App._queue_worker(state)

    assert passed_caches == expected_caches
    assert rerun_llm_calls == []
    assert [item["status"] for item in state.queue_items] == [main.status_value("done")] * 3

    for item, expected in (
        (item_a1, "王門を開く（ModA初回）"),
        (item_b, "王門を開く（ModB独立）"),
        (item_a2, "王門を開く（ModA別ジョブ）"),
    ):
        _, entries, _ = main.core.parse_localization_file(Path(item["output"]) / "japanese" / "events_l_japanese.yml")
        assert entries == {"shared_line": expected}


def test_runtime_setting_changes_apply_from_next_safe_batch_boundary(tmp_path, monkeypatch):
    """INV-53: 翻訳中の設定変更は実行中バッチを変えず、次の安全なバッチ境界から反映する。"""
    monkeypatch.setattr(main, "CACHE_ROOT", tmp_path / "cache")
    monkeypatch.setattr(main, "BACKUP_ROOT", tmp_path / "backup")
    monkeypatch.setattr(main, "UNATTENDED_LOG_ROOT", tmp_path / "unattended")
    monkeypatch.setattr(main, "SESSION_PATH", tmp_path / "session.json")
    monkeypatch.setattr(main, "RESUME_STATE_PATH", tmp_path / "resume_state.json")
    monkeypatch.setattr(main, "RESUME_HISTORY_PATH", tmp_path / "resume_history.jsonl")
    monkeypatch.setattr(main, "APP_PREFS_PATH", tmp_path / "app_preferences.json")
    monkeypatch.setattr(main, "record_error", lambda *args, **kwargs: None)

    src = tmp_path / "ModLive" / "events_l_english.yml"
    src.parent.mkdir(parents=True, exist_ok=True)
    src.write_text(
        'l_english:\n'
        ' k1:0 "First royal edict"\n'
        ' k2:0 "Second royal edict"\n'
        ' k3:0 "Third royal edict"\n'
        ' k4:0 "Fourth royal edict"\n'
        ' k5:0 "Fifth royal edict"\n',
        encoding="utf-8-sig",
    )

    progress_events = []
    session_saves = []
    controller = main.core.TranslationController(progress_callback=lambda payload: progress_events.append(payload))
    controller.update_runtime_settings(
        provider="Ollama", url="http://localhost:11434", model="model-a", api_key="",
        preset="CK3", batch_size=2, workers=1, glossary_path=None, dual_source=False,
    )

    state = SimpleNamespace(
        queue_items=[],
        current_queue_index=-1,
        events=queue.SimpleQueue(),
        controller=controller,
        worker=FakeThread(True),
        target_lang_var=FakeVar("japanese"),
        provider_var=FakeVar("Ollama"),
        url_var=FakeVar("http://localhost:11434"),
        model_var=FakeVar("model-a"),
        api_key_var=FakeVar(""),
        preset_var=FakeVar("CK3"),
        batch_var=FakeVar(2),
        workers_var=FakeVar(1),
        glossary_path_var=FakeVar(""),
        dual_var=FakeVar(False),
        translation_start_settings={
            "provider": "Ollama", "url": "http://localhost:11434", "model": "model-a",
            "api_key": "", "preset": "CK3", "batch": 2, "workers": 1,
            "glossary": None, "dual": False, "repair": True, "autoqa": False,
            "normalize_spacing": True, "extra_rules": "",
        },
        _normal_queue_locked=lambda: False,
        _refresh_queue_tree=lambda: None,
        _save_workspace_state=lambda _reason: None,
        _save_llm_preferences=lambda: None,
        save_session=lambda active=False, **_kwargs: session_saves.append(active),
        _checkpoint=lambda _payload: None,
        _register_cache_job=lambda _item: None,
        _item_has_remaining_translation_gap=lambda _item: False,
        _write_session_file=lambda **_kwargs: None,
    )
    state._safe_job_name = lambda p: main.App._safe_job_name(state, p)
    state._new_cache_path = lambda p: main.App._new_cache_path(state, p)
    state._ensure_item_cache = lambda item: main.App._ensure_item_cache(state, item)
    state._default_output = lambda _p, _lang: tmp_path / "out"

    main.App._append_queue(state, src)
    item = state.queue_items[0]

    batch_calls = []

    def fake_translate_batch(url, model, jobs, _source_lang, _glossary=None, preset="General",
                             dual_source=False, _controller=None, provider="Ollama", _api_key="",
                             _chinese_basis=False, **_kwargs):
        batch_calls.append((url, model, [j["key"] for j in jobs], preset, provider, dual_source))
        if len(batch_calls) == 1:
            # 1バッチ目の実行中に GUI 側の設定変更（実の apply_translation_settings_everywhere）を呼ぶ。
            state.provider_var.set("OpenAI")
            state.url_var.set("https://api.example.invalid/v1")
            state.model_var.set("model-b")
            state.preset_var.set("EU4")
            state.batch_var.set(3)
            state.workers_var.set(1)
            assert main.App.apply_translation_settings_everywhere(state, silent=True) is True
        return [f"訳_{model}_{j['key']}" for j in jobs]

    monkeypatch.setattr(main.core, "translate_batch", fake_translate_batch)

    state._active_normal_item_ids = [item["queue_item_id"]]
    main.App._queue_worker(state)

    assert len(batch_calls) == 2
    assert batch_calls[0] == ("http://localhost:11434", "model-a", ["k1", "k2"], "CK3", "Ollama", False)
    assert batch_calls[1] == ("https://api.example.invalid/v1", "model-b", ["k3", "k4", "k5"], "EU4", "OpenAI", False)

    batch_notifications = [ev for ev in progress_events if ev.get("kind") == "batch"]
    assert [(ev["active_model"], ev["active_batch"], ev["key_count"]) for ev in batch_notifications] == [
        ("model-a", 2, 2),
        ("model-b", 3, 3),
    ]
    assert session_saves == [True]
    assert item["status"] == main.status_value("done")

    _, entries, _ = main.core.parse_localization_file(Path(item["output"]) / "japanese" / "events_l_japanese.yml")
    assert entries == {
        "k1": "訳_model-a_k1",
        "k2": "訳_model-a_k2",
        "k3": "訳_model-b_k3",
        "k4": "訳_model-b_k4",
        "k5": "訳_model-b_k5",
    }

    cache = main.core.load_cache(Path(item["cache"]))
    old_k1 = main.core.translation_cache_key("Ollama", "model-a", "CK3", "english", "First royal edict", target_lang="japanese")
    new_k3 = main.core.translation_cache_key("OpenAI", "model-b", "EU4", "english", "Third royal edict", target_lang="japanese")
    assert cache.get(old_k1) == "訳_model-a_k1"
    assert cache.get(new_k3) == "訳_model-b_k3"


def _workspace_status_stub(tmp_path, *, search_query="", multi_select=False):
    class FakeNotebook:
        def __init__(self):
            self.selected = 0
            self.tabs = ["翻訳"]

        def select(self, idx=None):
            if idx is not None:
                self.selected = idx
            return self.selected

        def index(self, item):
            return len(self.tabs) if item == "end" else int(item)

        def tab(self, idx, option):
            return self.tabs[int(idx)] if option == "text" else ""

    state = SimpleNamespace(
        workspace_revision=0,
        _workspace_restore_data={},
        _workspace_selected_location_paths=[],
        _translation_status_save_after_id=None,
        _translation_status_pending_reason="",
        _restore_status_snapshot_cache=None,
        _restore_status_rows_cache=None,
        notebook=FakeNotebook(),
        queue_items=[],
        current_queue_index=-1,
        chinese_queue_items=[],
        chinese_queue_index=-1,
        normal_input_var=FakeVar(""),
        normal_output_var=FakeVar(str(tmp_path / "output")),
        chinese_target_lang_var=FakeVar("japanese"),
        chinese_target_display_var=FakeVar("日本語"),
        chinese_input_var=FakeVar(""),
        chinese_output_var=FakeVar(str(tmp_path / "output" / "中国語基準翻訳")),
        review_src_var=FakeVar(""),
        review_dst_var=FakeVar(""),
        diff_src_var=FakeVar(""),
        diff_dst_var=FakeVar(""),
        glossary_path_var=FakeVar(str(tmp_path / "glossary.json")),
        provider_var=FakeVar("Ollama"),
        url_var=FakeVar("http://localhost:11434"),
        model_var=FakeVar("model-a"),
        preset_var=FakeVar("CK3"),
        target_lang_var=FakeVar("japanese"),
        batch_var=FakeVar(40),
        workers_var=FakeVar(1),
        performance_preset_var=FakeVar(main.ui_status.performance_preset_label("standard")),
        repair_var=FakeVar(True),
        extra_rules_var=FakeVar(""),
        normalize_spacing_var=FakeVar(True),
        dual_var=FakeVar(False),
        autoqa_var=FakeVar(True),
        chinese_autoqa_var=FakeVar(True),
        profile_var=FakeVar(""),
        monitor_target_paths=[],
        monitor_path_var=FakeVar(""),
        monitor_interval_var=FakeVar(15),
        monitor_use_llm_var=FakeVar(True),
        monitor_check_translation_mods_var=FakeVar(True),
        monitor_provider_var=FakeVar("Ollama"),
        monitor_url_var=FakeVar("http://localhost:11434"),
        monitor_model_var=FakeVar(""),
        monitor_api_key_var=FakeVar(""),
        monitor_target_summary_var=FakeVar(""),
        discovery_multi_select_var=FakeVar(multi_select),
        mod_status_search_var=FakeVar(search_query),
        mod_status_search_result_var=FakeVar("1件 / 全2件" if search_query else ""),
        mod_status_summary_var=FakeVar(""),
        mod_status_game_filter_var=FakeVar(""),
        search_game_var=FakeVar("Crusader Kings III"),
        search_query_var=FakeVar("keep_search_tab"),
        search_selected_mod_paths=[],
        detected_mod_locations=[],
        mod_research_results=[],
        mod_research_thread=None,
        mod_research_stop_event=SimpleNamespace(clear=lambda: None),
        mod_research_stop_btn=FakeWidget(),
        mod_status_tree=FakeStatusTree(),
        events=queue.SimpleQueue(),
        _refresh_queue_tree=lambda: None,
        _select_chinese_target_language=lambda: None,
        _refresh_chinese_queue_tree=lambda: None,
        _set_target_lang=lambda lang, save=False: state.target_lang_var.set(lang),
        _clear_stale_external_translation_relation=main.App._clear_stale_external_translation_relation,
        _json_safe_state=main.App._json_safe_state,
        _save_shared_mod_state_cache=lambda _reason: None,
        _refresh_diagnostic_targets=lambda: None,
        _refresh_backup_restore_entries=lambda: None,
        _set_mod_status_selection_actions_enabled=lambda _enabled: None,
        _set_mod_status_detail_text=lambda _text: None,
        _set_monitor_scan_status=lambda *_args: None,
        _mod_research_worker=lambda *_args: None,
        refresh_translation_search_mods=lambda: None,
        after_idle=lambda _fn: None,
    )
    state._workspace_scalar = lambda var, default=None: main.App._workspace_scalar(state, var, default)
    state._workspace_selected_paths = lambda: main.App._workspace_selected_paths(state)
    state._collect_workspace_state = lambda reason="autosave": main.App._collect_workspace_state(state, reason)
    state._mod_status_matches_query = lambda result, query: main.App._mod_status_matches_query(state, result, query)
    state._populate_mod_status_tree = lambda results=None: main.App._populate_mod_status_tree(state, results)
    state._selected_mod_status_results = lambda: main.App._selected_mod_status_results(state)
    state._save_translation_status_state = lambda reason="update": main.App._save_translation_status_state(state, reason)
    state._snapshot_monitor_worker_settings = lambda: main.App._snapshot_monitor_worker_settings(state)
    return state


def test_mod_status_search_is_not_inherited_across_restart_restore_and_new_scan(tmp_path, monkeypatch):
    """INV-56: 翻訳状況の検索語は再起動・復元・新規調査のいずれでも引き継がない。"""
    workspace_path = tmp_path / "workspace_state.json"
    status_state_path = tmp_path / "translation_status_state.json"
    monkeypatch.setattr(main, "DATA_ROOT", tmp_path)
    monkeypatch.setattr(main, "OUTPUT_ROOT", tmp_path / "output")
    monkeypatch.setattr(main, "WORKSPACE_STATE_PATH", workspace_path)
    monkeypatch.setattr(main, "TRANSLATION_STATUS_STATE_PATH", status_state_path)
    monkeypatch.setattr(main, "MOD_STATUS_CACHE_PATH", tmp_path / "mod_status_cache.json")
    monkeypatch.setattr(main, "SHARED_MOD_STATE_CACHE_PATH", tmp_path / "shared_mod_state_cache.json")
    errors = []
    monkeypatch.setattr(main, "record_error", lambda label, exc=None, detail="": errors.append((label, exc, detail)))

    # 1. 再起動（保存→復元）：検索語が入っていても保存は空で、古いファイルに検索語があっても復元時に空になる。
    before_restart = _workspace_status_stub(tmp_path, search_query="knight", multi_select=True)
    main.App._save_workspace_state(before_restart, "exit")
    saved = main.core.load_json(workspace_path, {})
    assert saved["translation_status"]["search"] == ""
    assert saved["translation_status"]["multi_select"] is True
    assert saved["translation_search"]["query"] == "keep_search_tab"

    saved["translation_status"]["search"] = "stale_saved_query"
    main.core.save_json(workspace_path, saved)

    restarted = _workspace_status_stub(tmp_path, search_query="leftover_before_restore", multi_select=False)
    main.App._restore_workspace_state(restarted)
    assert errors == []
    assert restarted.mod_status_search_var.get() == ""
    assert restarted.discovery_multi_select_var.get() is True
    assert restarted.search_query_var.get() == "keep_search_tab"

    # 2. キャッシュ復元：検索語が残っていても復元時にクリアされ、絞り込みなしで全件が表示される。
    restarted.mod_status_search_var.set("knight")
    restarted.mod_status_search_result_var.set("1件 / 全2件")
    rows = [
        {"mod": "Knight Mod", "status": "翻訳なし", "path": str(tmp_path / "ModKnight")},
        {"mod": "Merchant Mod", "status": "翻訳なし", "path": str(tmp_path / "ModMerchant")},
    ]
    main.App._apply_restored_mod_status(
        restarted,
        {"version": main.MOD_STATUS_CACHE_VERSION, "items": {}, "_restore_target_lang": "japanese"},
        rows,
        [],
    )
    assert restarted.mod_status_search_var.get() == ""
    assert restarted.mod_status_search_result_var.get() == ""
    assert len(restarted.mod_status_tree.rows) == 2
    assert errors == []
    assert main.core.load_json(status_state_path, {}).get("search") == ""

    # 3. 新規調査：スレッドを同期差し替えで通し、replace=True で検索語・結果表示がクリアされる。
    restarted.mod_status_search_var.set("knight")
    restarted.mod_status_search_result_var.set("1件 / 全2件")
    started_threads = []

    class FakeSyncThread:
        def __init__(self, target=None, args=(), daemon=True, **_kwargs):
            self.target = target
            self.args = args
            self.daemon = daemon

        def start(self):
            started_threads.append((self.target, self.args))

        def is_alive(self):
            return False

    monkeypatch.setattr(main.threading, "Thread", FakeSyncThread)
    main.App._start_mod_research(restarted, [str(tmp_path / "ModKnight")], replace=True)
    assert restarted.mod_status_search_var.get() == ""
    assert restarted.mod_status_search_result_var.get() == ""
    assert len(started_threads) == 1
    assert errors == []


def _session_stub(tmp_path, *, running=False):
    state = _workspace_status_stub(tmp_path)
    state.workspace_revision = 2
    state.current_queue_index = 0
    state.controller = main.core.TranslationController() if running else None
    state.worker = FakeThread(True) if running else None
    state.stop_btn = FakeWidget()
    state.progress_text = FakeVar("")
    state.translation_start_settings = {}
    state._save_llm_preferences = lambda: None
    state._save_diagnostic_state = lambda _reason="update": None
    state._safe_job_name = lambda p: main.App._safe_job_name(state, p)
    state._new_cache_path = lambda p: main.App._new_cache_path(state, p)
    state._ensure_item_cache = lambda item: main.App._ensure_item_cache(state, item)
    state._settings_dict = lambda: main.App._settings_dict(state)
    state._append_resume_history = lambda event, data: main.App._append_resume_history(state, event, data)
    state._save_workspace_state = lambda reason="autosave": main.App._save_workspace_state(state, reason)
    state._write_session_file = lambda active=False, restore_on_launch=False, checkpoint=None: main.App._write_session_file(
        state, active=active, restore_on_launch=restore_on_launch, checkpoint=checkpoint
    )
    state.save_session = lambda active=False, restore_on_launch=None: main.App.save_session(
        state, active=active, restore_on_launch=restore_on_launch
    )
    state._queue_item_is_completed = lambda item: main.App._queue_item_is_completed(state, item)
    state._save_exit_state = lambda: main.App._save_exit_state(state)
    state._workspace_saved_at_ns = lambda: main.App._workspace_saved_at_ns(state)
    state._load_resume_candidate = lambda: main.App._load_resume_candidate(state)
    state.restore_session = lambda data=None: main.App.restore_session(state, data)
    state._disable_resume_offer = lambda: main.App._disable_resume_offer(state)
    state._delete_session = lambda: main.App._delete_session(state)
    return state


def _isolate_session_paths(tmp_path, monkeypatch):
    paths = {
        "session": tmp_path / "app_home" / "session.json",
        "resume": tmp_path / "app_home" / "resume_state.json",
        "history": tmp_path / "logs" / "resume_history.jsonl",
        "workspace": tmp_path / "app_home" / "workspace_state.json",
        "status_state": tmp_path / "cache" / "translation_status_state.json",
        "cache_root": tmp_path / "cache",
        "glossary": tmp_path / "app_home" / "glossary.json",
    }
    monkeypatch.setattr(main, "DATA_ROOT", tmp_path)
    monkeypatch.setattr(main, "APP_HOME", tmp_path / "app_home")
    monkeypatch.setattr(main, "OUTPUT_ROOT", tmp_path / "output")
    monkeypatch.setattr(main, "CACHE_ROOT", paths["cache_root"])
    monkeypatch.setattr(main, "SESSION_PATH", paths["session"])
    monkeypatch.setattr(main, "RESUME_STATE_PATH", paths["resume"])
    monkeypatch.setattr(main, "RESUME_HISTORY_PATH", paths["history"])
    monkeypatch.setattr(main, "WORKSPACE_STATE_PATH", paths["workspace"])
    monkeypatch.setattr(main, "TRANSLATION_STATUS_STATE_PATH", paths["status_state"])
    monkeypatch.setattr(main, "MOD_STATUS_CACHE_PATH", tmp_path / "cache" / "mod_status_cache.json")
    monkeypatch.setattr(main, "SHARED_MOD_STATE_CACHE_PATH", tmp_path / "cache" / "shared_mod_state_cache.json")
    monkeypatch.setattr(main, "DIAGNOSTIC_STATE_PATH", tmp_path / "cache" / "diagnostic_state.json")
    monkeypatch.setattr(main, "APP_PREFS_PATH", tmp_path / "app_home" / "app_preferences.json")
    monkeypatch.setattr(main, "DEFAULT_GLOSSARY", paths["glossary"])
    errors = []
    monkeypatch.setattr(main, "record_error", lambda label, exc=None, detail="": errors.append((label, exc, detail)))
    return paths, errors


def test_save_and_stop_and_exit_restore_interrupted_work_via_workspace(tmp_path, monkeypatch):
    """INV-54: セーブして中断と通常終了の実保存経路から、次回起動の workspace 自動復元でキュー・状態・設定・キャッシュが戻る。"""
    paths, errors = _isolate_session_paths(tmp_path, monkeypatch)
    ticks = iter(range(1_000, 100_000, 1_000))
    monkeypatch.setattr(main.time, "time_ns", lambda: next(ticks))

    mod_0 = tmp_path / "ModDone"
    mod_dir = tmp_path / "ModA"
    out_dir = tmp_path / "output" / "ModA_ja"
    cache_0 = paths["cache_root"] / "job0" / main.core.CACHE_FILE_NAME
    cache_file = paths["cache_root"] / "job1" / main.core.CACHE_FILE_NAME
    custom_glossary = str(tmp_path / "custom_glossary.json")

    running = _session_stub(tmp_path, running=True)
    running.queue_items = [
        {
            "input": str(mod_0),
            "output": str(tmp_path / "output" / "ModDone_ja"),
            "cache": str(cache_0),
            "status": main.status_value("done"),
            "queue_item_id": "item-0",
        },
        {
            "input": str(mod_dir),
            "output": str(out_dir),
            "cache": str(cache_file),
            "status": main.status_value("translating"),
            "queue_item_id": "item-1",
        },
    ]
    running.current_queue_index = 1
    running.provider_var.set("OpenAI")
    running.url_var.set("https://api.example.invalid/v1")
    running.model_var.set("model-x")
    running.preset_var.set("EU4")
    running.batch_var.set(25)
    running.workers_var.set(3)
    running.repair_var.set(False)
    running.dual_var.set(True)
    running.autoqa_var.set(False)
    running.normalize_spacing_var.set(False)
    running.extra_rules_var.set("敬体を使わない")
    running.glossary_path_var.set(custom_glossary)
    running.translation_start_settings = {"extra_rules": "敬体を使わない"}

    # 1. 実の save_and_stop → save_session → _write_session_file → _save_workspace_state を通す。
    main.App.save_and_stop(running)

    assert running.controller.stop_event.is_set() is True
    assert running.controller.save_stop_event.is_set() is True
    assert running.stop_btn.state_value == "disabled"
    assert paths["session"].exists() and paths["resume"].exists() and paths["workspace"].exists()
    stop_session = main.core.load_json(paths["session"], {})
    stop_workspace = main.core.load_json(paths["workspace"], {})
    assert stop_session["active"] is True and stop_session["restore_on_launch"] is True
    assert stop_session["saved_at_ns"] < stop_workspace["saved_at_ns"]

    # 2. 続けて通常終了の実 _save_exit_state（_save_workspace_state → _write_session_file → _save_workspace_state）を通す。
    main.App._save_exit_state(running)

    exit_session = main.core.load_json(paths["session"], {})
    exit_workspace = main.core.load_json(paths["workspace"], {})
    assert exit_session["active"] is True and exit_session["restore_on_launch"] is True
    assert exit_session["saved_at_ns"] > stop_workspace["saved_at_ns"]
    assert exit_workspace["saved_at_ns"] > exit_session["saved_at_ns"]
    history_rows = [json.loads(line) for line in paths["history"].read_text(encoding="utf-8").splitlines()]
    assert sum(1 for row in history_rows if row["event"] == "state_saved" and row["active"] is True) == 2

    # 3. 次回起動相当で実の _restore_workspace_state を通し、キュー・中断再開可・位置・設定・キャッシュ割当が戻る。
    restarted = _session_stub(tmp_path, running=False)
    restarted.current_queue_index = -1
    main.App._restore_workspace_state(restarted)

    assert errors == []
    assert len(restarted.queue_items) == 2
    assert restarted.queue_items[0]["status"] == main.status_value("done")
    restored_item = restarted.queue_items[1]
    assert restored_item["input"] == str(mod_dir)
    assert restored_item["output"] == str(out_dir)
    assert restored_item["cache"] == str(cache_file)
    assert restored_item["status"] == main.status_value("interrupted_resumable")
    assert restarted.current_queue_index == 1
    assert restarted.provider_var.get() == "OpenAI"
    assert restarted.url_var.get() == "https://api.example.invalid/v1"
    assert restarted.model_var.get() == "model-x"
    assert restarted.preset_var.get() == "EU4"
    assert restarted.batch_var.get() == 25
    assert restarted.workers_var.get() == 3
    assert restarted.repair_var.get() is False
    assert restarted.dual_var.get() is True
    assert restarted.autoqa_var.get() is False
    assert restarted.normalize_spacing_var.get() is False
    assert restarted.extra_rules_var.get() == "敬体を使わない"
    assert restarted.glossary_path_var.get() == custom_glossary


def test_session_fallback_respects_saved_at_ns_and_declining_prevents_reoffer(tmp_path, monkeypatch):
    """INV-54（予備のセッション経路）：workspace が無い・壊れた・クラッシュ時の checkpoint で候補を復元し、新旧判定と辞退後の非再提示を守る。"""
    paths, errors = _isolate_session_paths(tmp_path, monkeypatch)

    def write_snapshot(path, saved_at_ns, model_name):
        main.core.save_json(path, {
            "schema_version": 1,
            "app_version": main.APP_VERSION,
            "data_root": str(tmp_path),
            "saved_at_ns": saved_at_ns,
            "active": True,
            "restore_on_launch": True,
            "queue": [{
                "input": str(tmp_path / "ModA"),
                "output": str(tmp_path / "out"),
                "cache": str(paths["cache_root"] / "job1" / main.core.CACHE_FILE_NAME),
                "status": main.status_value("translating"),
            }],
            "queue_index": 0,
            "settings": {"model": model_name},
        })

    # 1. workspace_state.json が欠けているとき、セッション経路が候補を返して復元（はい）でき、復元後は再提示しない。
    write_snapshot(paths["resume"], 1_000, "from-fallback")
    assert not paths["workspace"].exists()
    fallback_state = _session_stub(tmp_path, running=False)
    data, chosen_path = main.App._load_resume_candidate(fallback_state)
    assert chosen_path == paths["resume"]
    assert data["settings"]["model"] == "from-fallback"

    yes_calls = []
    monkeypatch.setattr(main.messagebox, "askyesno", lambda title, message: yes_calls.append(message) or True)
    current_model = fallback_state.model_var.get()
    main.App._offer_restore_session(fallback_state)
    assert len(yes_calls) == 1
    assert fallback_state.model_var.get() == current_model
    assert fallback_state.queue_items[0]["status"] == main.status_value("interrupted_resumable")
    main.App._offer_restore_session(fallback_state)
    assert len(yes_calls) == 1

    # 2. workspace_state.json の方が新しいときは古い session / resume_state を無視する。
    write_snapshot(paths["session"], 1_000, "from-session")
    write_snapshot(paths["resume"], 2_000, "from-resume")
    main.core.save_json(paths["workspace"], {"saved_at_ns": 3_000})

    state = _session_stub(tmp_path, running=False)
    assert main.App._load_resume_candidate(state) == ({}, None)

    # 3. クラッシュ時の checkpoint 等で workspace より新しく、resume_state が最新ならそちらを選ぶ。
    write_snapshot(paths["session"], 3_500, "from-session")
    write_snapshot(paths["resume"], 4_000, "from-resume")
    data, chosen_path = main.App._load_resume_candidate(state)
    assert chosen_path == paths["resume"]
    assert data["settings"]["model"] == "from-resume"

    # 4. 復元確認で「いいえ」を選ぶと session.json 削除・resume_state 無効化となり再提示しない。
    no_calls = []
    monkeypatch.setattr(main.messagebox, "askyesno", lambda title, message: no_calls.append(message) or False)

    main.App._offer_restore_session(state)
    assert len(no_calls) == 1
    assert not paths["session"].exists()
    disabled_resume = main.core.load_json(paths["resume"], {})
    assert disabled_resume["active"] is False
    assert disabled_resume["restore_on_launch"] is False
    history_rows = [json.loads(line) for line in paths["history"].read_text(encoding="utf-8").splitlines()]
    assert any(row["event"] == "restore_declined" for row in history_rows)

    main.App._offer_restore_session(state)
    assert len(no_calls) == 1
    assert main.App._load_resume_candidate(state) == ({}, None)
    assert errors == []


def test_process_file_checkpoint_excludes_api_key_and_term_meta(tmp_path, monkeypatch):
    """R0960 A: process_file の checkpoint と保存される session/resume に API キー・url・term_meta が残らない。"""
    paths, errors = _isolate_session_paths(tmp_path, monkeypatch)
    monkeypatch.setattr(main.time, "time_ns", lambda: 5_000_000_000)

    src = tmp_path / "ModSecret" / "events_l_english.yml"
    out = tmp_path / "output" / "events_l_japanese.yml"
    src.parent.mkdir(parents=True, exist_ok=True)
    src.write_text('l_english:\n k1:0 "Hail the King"\n', encoding="utf-8-sig")

    secret_url = "https://user:pw@host/v1?key=sk-FAKE-TEST&model=x"
    state = _session_stub(tmp_path, running=True)
    state.url_var.set(secret_url)
    state.queue_items = [{"input": str(src), "output": str(out), "status": main.status_value("translating")}]
    state.translation_start_settings = {
        "provider": "OpenAI", "url": secret_url, "model": "model-x",
        "preset": "CK3", "batch": 10, "workers": 1, "repair": True,
        "normalize_spacing": True, "dual": False, "autoqa": False, "extra_rules": "",
    }
    captured = []

    def on_checkpoint(payload):
        captured.append(payload)
        main.App._checkpoint(state, payload)

    controller = main.core.TranslationController(checkpoint_callback=on_checkpoint)
    controller.update_runtime_settings(
        provider="OpenAI", url=secret_url, model="model-x",
        api_key="sk-FAKE-TEST", preset="CK3", batch_size=10, workers=1, dual_source=False,
    )
    monkeypatch.setattr(main.core, "translate_batch", lambda _u, _m, jobs, *_a, **_kw: ["王万歳" for _ in jobs])

    main.core.process_file(
        src, out, secret_url, "model-x", "japanese", {}, 1, False, 10,
        controller=controller, glossary={"King": "王"}, preset="CK3", dual_source=False,
        cache_file=None, provider="OpenAI", api_key="sk-FAKE-TEST",
        term_meta={"King": {"kind": "proper"}},
    )

    assert captured
    runtime = captured[-1]["runtime_settings"]
    assert set(runtime) == {"provider", "model", "preset", "dual_source", "batch_size", "workers"}
    assert "url" not in runtime
    assert "api_key" not in runtime
    assert "term_meta" not in runtime
    assert "glossary" not in runtime
    checkpoint_dump = json.dumps(captured[-1], ensure_ascii=False)
    assert "sk-FAKE-TEST" not in checkpoint_dump
    assert "pw" not in checkpoint_dump
    for persisted in (paths["session"], paths["resume"]):
        loaded = json.loads(persisted.read_text(encoding="utf-8"))
        persisted_cp = json.dumps(loaded["checkpoint"], ensure_ascii=False)
        assert "url" not in loaded["checkpoint"]["runtime_settings"]
        assert "sk-FAKE-TEST" not in persisted_cp
        assert "pw" not in persisted_cp
        assert '"api_key"' not in persisted_cp
        assert '"term_meta"' not in persisted_cp
        # R0985=A: 新規作成される session/resume の settings.url には認証情報・非許可クエリ付きの URL を書かない。
        assert loaded["settings"]["url"] != secret_url
        assert "pw" not in persisted.read_text(encoding="utf-8")
        assert "sk-FAKE-TEST" not in persisted.read_text(encoding="utf-8")
    assert errors == []


def test_collect_error_logs_sanitizes_nested_secrets_in_session_and_resume_zip(tmp_path, monkeypatch):
    """R0960 B: 診断 ZIP の session_sanitized.json と resume_state_sanitized.json から入れ子の秘密と URL 認証情報を除去する。"""
    paths, errors = _isolate_session_paths(tmp_path, monkeypatch)
    diag_root = tmp_path / "logs" / "診断"
    log_root = tmp_path / "logs"
    monkeypatch.setattr(main, "DATA_ROOT", tmp_path)
    monkeypatch.setattr(main, "DIAGNOSTIC_LOG_ROOT", diag_root)
    monkeypatch.setattr(main, "LOG_ROOT", log_root)

    class _FixedDateTime(main.datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2026, 11, 30, 18, 0, 0, tzinfo=tz)

    monkeypatch.setattr(main, "datetime", _FixedDateTime)
    notices = []
    monkeypatch.setattr(main.messagebox, "showinfo", lambda _t, msg: notices.append(msg))
    monkeypatch.setattr(main.messagebox, "showerror", lambda _t, msg: errors.append(("showerror", msg, "")))

    secret_url = "https://user:pw@host/v1?key=sk-FAKE-TEST&model=x"
    nested_url = "https://alice:pw2@api.example.invalid/v1?access_token=sk-FAKE-TEST-TOK&model=x"
    plain_note = "plain text key=keep-me & not a url"
    dirty_payload = {
        "schema_version": 1,
        "saved_at_ns": 10_000,
        "api_key": "sk-FAKE-TEST-TOP",
        "settings": {"provider": "OpenAI", "model": "model-x", "url": secret_url},
        "checkpoint": {
            "current_file": "events_l_english.yml",
            "note": plain_note,
            "endpoint_url": nested_url,
            "runtime_settings": {
                "provider": "OpenAI",
                "model": "model-x",
                "api_key": "sk-FAKE-TEST",
                "authorization": "Bearer sk-FAKE-TEST-AUTH",
            },
        },
    }
    main.core.save_json(paths["session"], dirty_payload)
    main.core.save_json(paths["resume"], dirty_payload)

    state = SimpleNamespace(
        ui_language="japanese",
        provider_var=FakeVar("OpenAI"),
        model_var=FakeVar("model-x"),
        monitor_provider_var=FakeVar("Ollama"),
        monitor_model_var=FakeVar(""),
    )
    main.App.collect_error_logs(state)

    assert errors == []
    assert notices
    expected_zip = diag_root / "ParadoxLocalizationTranslator_diagnostics_20261130_180000.zip"
    assert expected_zip.exists()
    with zipfile.ZipFile(expected_zip, "r") as zf:
        for member in ("session_sanitized.json", "resume_state_sanitized.json"):
            text = zf.read(member).decode("utf-8")
            assert "sk-FAKE-TEST" not in text
            assert "pw" not in text
            parsed = json.loads(text)
            assert "api_key" not in parsed
            assert "model=x" in parsed["settings"]["url"]
            assert "model=x" in parsed["checkpoint"]["endpoint_url"]
            assert parsed["checkpoint"]["current_file"] == "events_l_english.yml"
            assert parsed["checkpoint"]["note"] == plain_note
            rt = parsed["checkpoint"]["runtime_settings"]
            assert "api_key" not in rt
            assert "authorization" not in rt
            assert rt["model"] == "model-x"


def test_collect_error_logs_redacts_schemeless_fragment_and_unparseable_urls(tmp_path, monkeypatch):
    """R0960 B2: 診断 ZIP の URL 欄でスキーム省略・fragment・解析不能を伏せ、ホストとパスを残す。"""
    paths, errors = _isolate_session_paths(tmp_path, monkeypatch)
    diag_root = tmp_path / "logs" / "診断"
    log_root = tmp_path / "logs"
    monkeypatch.setattr(main, "DATA_ROOT", tmp_path)
    monkeypatch.setattr(main, "DIAGNOSTIC_LOG_ROOT", diag_root)
    monkeypatch.setattr(main, "LOG_ROOT", log_root)

    class _FixedDateTime(main.datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2026, 11, 30, 18, 25, 0, tzinfo=tz)

    monkeypatch.setattr(main, "datetime", _FixedDateTime)
    notices = []
    monkeypatch.setattr(main.messagebox, "showinfo", lambda _t, msg: notices.append(msg))
    monkeypatch.setattr(main.messagebox, "showerror", lambda _t, msg: errors.append(("showerror", msg, "")))

    schemeless_url = "user:pw@host/v1?key=sk-FAKE-TEST&model=x"
    fragment_url = "https://user:pw@host:8443/v1?key=sk-FAKE-TEST&model=x#access_token=sk-FAKE-TEST-FRAG"
    unparseable_ipv6 = "https://user:pw@[::1:bad/v1?key=sk-FAKE-TEST"
    unparseable_port = "http://user:pw@host:badport/v1?key=sk-FAKE-TEST"
    payload = {
        "schema_version": 1,
        "saved_at_ns": 10_000,
        "settings": {"provider": "OpenAI", "model": "model-x", "url": schemeless_url},
        "checkpoint": {
            "current_file": "events_l_english.yml",
            "endpoint_url": fragment_url,
            "base_url": unparseable_ipv6,
            "proxy_url": unparseable_port,
        },
    }
    main.core.save_json(paths["session"], payload)
    main.core.save_json(paths["resume"], payload)

    state = SimpleNamespace(
        ui_language="japanese",
        provider_var=FakeVar("OpenAI"),
        model_var=FakeVar("model-x"),
        monitor_provider_var=FakeVar("Ollama"),
        monitor_model_var=FakeVar(""),
    )
    main.App.collect_error_logs(state)

    assert errors == []
    assert notices
    expected_zip = diag_root / "ParadoxLocalizationTranslator_diagnostics_20261130_182500.zip"
    assert expected_zip.exists()
    with zipfile.ZipFile(expected_zip, "r") as zf:
        for member in ("session_sanitized.json", "resume_state_sanitized.json"):
            text = zf.read(member).decode("utf-8")
            assert "sk-FAKE-TEST" not in text
            assert "pw" not in text
            assert "access_token" not in text
            parsed = json.loads(text)
            # (a) スキーム省略：ホスト・パス・非秘密クエリを残し、userinfo と秘密クエリを除去/伏せ字
            assert parsed["settings"]["url"].startswith("host/v1?")
            assert "model=x" in parsed["settings"]["url"]
            assert "@" not in parsed["settings"]["url"]
            # (b) fragment 付き：スキーム・ホスト・ポート・パス・非秘密クエリを残し、userinfo と fragment を落とす
            assert parsed["checkpoint"]["endpoint_url"].startswith("https://host:8443/v1?")
            assert "model=x" in parsed["checkpoint"]["endpoint_url"]
            assert "#" not in parsed["checkpoint"]["endpoint_url"]
            assert "@" not in parsed["checkpoint"]["endpoint_url"]
            # (c) 解析不能：元の値を出さず固定の伏せ字文字列にする
            assert parsed["checkpoint"]["base_url"] == "[REDACTED_URL]"
            assert parsed["checkpoint"]["proxy_url"] == "[REDACTED_URL]"
            # URL 以外の通常文字列は変えない
            assert parsed["checkpoint"]["current_file"] == "events_l_english.yml"

    # 元の session.json / resume_state.json の settings.url は変更されない。
    for persisted in (paths["session"], paths["resume"]):
        assert json.loads(persisted.read_text(encoding="utf-8"))["settings"]["url"] == schemeless_url


def test_collect_error_logs_url_query_uses_allowlist(tmp_path, monkeypatch):
    """R0960 B3: 診断 ZIP の URL クエリは許可リスト方式（model・api-version のみ値保持、他は REDACTED）。"""
    paths, errors = _isolate_session_paths(tmp_path, monkeypatch)
    diag_root = tmp_path / "logs" / "診断"
    log_root = tmp_path / "logs"
    monkeypatch.setattr(main, "DATA_ROOT", tmp_path)
    monkeypatch.setattr(main, "DIAGNOSTIC_LOG_ROOT", diag_root)
    monkeypatch.setattr(main, "LOG_ROOT", log_root)

    class _FixedDateTime(main.datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2026, 11, 30, 18, 28, 0, tzinfo=tz)

    monkeypatch.setattr(main, "datetime", _FixedDateTime)
    notices = []
    monkeypatch.setattr(main.messagebox, "showinfo", lambda _t, msg: notices.append(msg))
    monkeypatch.setattr(main.messagebox, "showerror", lambda _t, msg: errors.append(("showerror", msg, "")))

    query_url = (
        "https://host/v1?"
        "api-key=sk-FAKE-TEST-1&X-Api-Key=sk-FAKE-TEST-2&access-token=sk-FAKE-TEST-3"
        "&auth=sk-FAKE-TEST-4&custom-param=sk-FAKE-TEST-5"
        "&model=x&api-version=2024-01-01&api_version=2024-02-01"
    )
    payload = {
        "schema_version": 1,
        "saved_at_ns": 10_000,
        "settings": {"provider": "OpenAI", "model": "model-x", "url": query_url},
    }
    main.core.save_json(paths["session"], payload)
    main.core.save_json(paths["resume"], payload)

    state = SimpleNamespace(
        ui_language="japanese",
        provider_var=FakeVar("OpenAI"),
        model_var=FakeVar("model-x"),
        monitor_provider_var=FakeVar("Ollama"),
        monitor_model_var=FakeVar(""),
    )
    main.App.collect_error_logs(state)

    assert errors == []
    assert notices
    expected_zip = diag_root / "ParadoxLocalizationTranslator_diagnostics_20261130_182800.zip"
    assert expected_zip.exists()
    with zipfile.ZipFile(expected_zip, "r") as zf:
        for member in ("session_sanitized.json", "resume_state_sanitized.json"):
            text = zf.read(member).decode("utf-8")
            assert "sk-FAKE-TEST" not in text
            redacted_url = json.loads(text)["settings"]["url"]
            assert redacted_url.startswith("https://host/v1?")
            assert "api-key=REDACTED" in redacted_url
            assert "X-Api-Key=REDACTED" in redacted_url
            assert "access-token=REDACTED" in redacted_url
            assert "auth=REDACTED" in redacted_url
            assert "custom-param=REDACTED" in redacted_url
            assert "model=x" in redacted_url
            assert "api-version=2024-01-01" in redacted_url
            assert "api_version=2024-02-01" in redacted_url

    # 元の session.json / resume_state.json の settings.url は変更されない。
    for persisted in (paths["session"], paths["resume"]):
        assert json.loads(persisted.read_text(encoding="utf-8"))["settings"]["url"] == query_url


def test_startup_scrub_removes_persisted_secrets_without_touching_clean_files(tmp_path, monkeypatch):
    """R0960 C: 起動時の掃除（実 App.__init__ 経路）で既存 session/resume の秘密を除去し、saved_at_ns・queue を保ち、無害ファイルは書込0回。"""
    paths, errors = _isolate_session_paths(tmp_path, monkeypatch)
    monkeypatch.setattr(main.time, "time_ns", lambda: 20_000)

    class _FixedDateTime(main.datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2026, 11, 30, 18, 0, 0, tzinfo=tz)

    monkeypatch.setattr(main, "datetime", _FixedDateTime)
    monkeypatch.setattr(main, "APP_HOME", tmp_path / "設定")
    monkeypatch.setattr(main, "CACHE_ROOT", tmp_path / "キャッシュ")
    monkeypatch.setattr(main, "BACKUP_ROOT", tmp_path / "バックアップ")
    monkeypatch.setattr(main, "ERROR_LOG_ROOT", tmp_path / "logs" / "エラー")
    (tmp_path / "logs" / "エラー").mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(main, "_collect_native_crash_reports", lambda: None)
    monkeypatch.setattr(main, "_mark_runtime_started", lambda: None)
    monkeypatch.setattr(main.faulthandler, "enable", lambda **_kw: None)

    class _StopAfterStartup(Exception):
        pass

    class _DummyStartupApp(main.App):
        def title(self, *_a, **_kw):
            raise _StopAfterStartup()

    monkeypatch.setattr(main.BaseTk, "__init__", lambda self: None)

    def _run_startup_init():
        dummy = _DummyStartupApp.__new__(_DummyStartupApp)
        try:
            main.App.__init__(dummy)
        except _StopAfterStartup:
            pass
        finally:
            handle = getattr(dummy, "_fatal_log_handle", None)
            if handle is not None:
                handle.close()

    dirty = {
        "schema_version": 1,
        "saved_at_ns": 12_345,
        "active": True,
        "restore_on_launch": True,
        "queue": [{"input": str(tmp_path / "ModA"), "status": main.status_value("interrupted_resumable")}],
        "checkpoint": {
            "runtime_settings": {"provider": "OpenAI", "model": "model-x", "api_key": "sk-FAKE-TEST"},
        },
    }
    main.core.save_json(paths["session"], dirty)
    main.core.save_json(paths["resume"], dirty)

    _run_startup_init()
    for persisted in (paths["session"], paths["resume"]):
        raw = persisted.read_text(encoding="utf-8")
        assert "sk-FAKE-TEST" not in raw
        loaded = json.loads(raw)
        assert loaded["saved_at_ns"] == 12_345
        assert loaded["queue"] == dirty["queue"]
        assert loaded["checkpoint"]["runtime_settings"] == {"provider": "OpenAI", "model": "model-x"}

    # 秘密が無い状態では再起動しても書き込み 0 回。
    writes = []
    orig_save = main.core.save_json
    monkeypatch.setattr(main.core, "save_json", lambda path, data: (writes.append(path), orig_save(path, data)))
    _run_startup_init()
    assert writes == []

    # 保存直前の二重防御（_write_session_file と _disable_resume_offer）。
    state = _session_stub(tmp_path, running=False)
    state.queue_items = list(dirty["queue"])
    main.App._write_session_file(
        state, active=True, restore_on_launch=True,
        checkpoint={"runtime_settings": {"api_key": "sk-FAKE-TEST", "model": "model-y"}},
    )
    for persisted in (paths["session"], paths["resume"]):
        assert "sk-FAKE-TEST" not in persisted.read_text(encoding="utf-8")

    orig_save(paths["resume"], dirty)
    main.App._disable_resume_offer(state)
    disabled_raw = paths["resume"].read_text(encoding="utf-8")
    assert "sk-FAKE-TEST" not in disabled_raw
    assert json.loads(disabled_raw)["active"] is False
    assert errors == []


def test_startup_scrub_and_session_save_preserve_harmless_hyphenated_keys(tmp_path, monkeypatch):
    """R0960 C2: 通常保存と起動時掃除は max-token のような無害なハイフン入りキーを残し書き換えない。"""
    paths, errors = _isolate_session_paths(tmp_path, monkeypatch)
    monkeypatch.setattr(main.time, "time_ns", lambda: 25_000)

    clean_with_hyphen = {
        "schema_version": 1,
        "saved_at_ns": 25_000,
        "active": False,
        "restore_on_launch": False,
        "checkpoint": {"limits": {"max-token": 4096}},
    }
    main.core.save_json(paths["session"], clean_with_hyphen)
    main.core.save_json(paths["resume"], clean_with_hyphen)

    # 起動時掃除で無害なハイフン入りキーだけなら書き換え 0 回、値もそのまま残る。
    writes = []
    orig_save = main.core.save_json
    monkeypatch.setattr(main.core, "save_json", lambda path, data: (writes.append(path), orig_save(path, data)))
    assert main._scrub_persisted_session_secrets() == 0
    assert writes == []
    for persisted in (paths["session"], paths["resume"]):
        loaded = json.loads(persisted.read_text(encoding="utf-8"))
        assert loaded["checkpoint"]["limits"]["max-token"] == 4096

    # 通常保存でも api_key・x-api-key は除去しつつ max-token は残る。
    monkeypatch.setattr(main.core, "save_json", orig_save)
    state = _session_stub(tmp_path, running=False)
    main.App._write_session_file(
        state,
        active=True,
        restore_on_launch=True,
        checkpoint={
            "limits": {"max-token": 4096},
            "runtime_settings": {
                "api_key": "sk-FAKE-TEST",
                "x-api-key": "sk-FAKE-TEST-2",
                "model": "model-z",
            },
        },
    )
    for persisted in (paths["session"], paths["resume"]):
        raw = persisted.read_text(encoding="utf-8")
        assert "sk-FAKE-TEST" not in raw
        loaded = json.loads(raw)
        assert loaded["checkpoint"]["limits"]["max-token"] == 4096
        assert "api_key" not in loaded["checkpoint"]["runtime_settings"]
        assert "x-api-key" not in loaded["checkpoint"]["runtime_settings"]
        assert loaded["checkpoint"]["runtime_settings"]["model"] == "model-z"
    assert errors == []


def test_workspace_restore_preserves_zero_queue_index_and_defaults_missing_to_minus_one(tmp_path, monkeypatch):
    """R0960 D: workspace 復元で通常・中国語キューの位置 0 は 0 のまま戻り、None・欠損は -1 になる。"""
    paths, errors = _isolate_session_paths(tmp_path, monkeypatch)

    # 1. queue_index == 0 が通常・中国語とも 0 のまま復元される。
    main.core.save_json(paths["workspace"], {
        "schema_version": 3,
        "app_version": main.APP_VERSION,
        "data_root": str(tmp_path),
        "normal_translation": {"queue": [], "queue_index": 0},
        "chinese_translation": {"queue": [], "queue_index": 0},
    })
    restarted = _session_stub(tmp_path, running=False)
    restarted.current_queue_index = -1
    restarted.chinese_queue_index = -1
    main.App._restore_workspace_state(restarted)
    assert errors == []
    assert restarted.current_queue_index == 0
    assert restarted.chinese_queue_index == 0

    # 2. None および欠損は -1 になる。
    for normal_section, chinese_section in (
        ({"queue": [], "queue_index": None}, {"queue": [], "queue_index": None}),
        ({"queue": []}, {"queue": []}),
    ):
        main.core.save_json(paths["workspace"], {
            "schema_version": 3,
            "app_version": main.APP_VERSION,
            "data_root": str(tmp_path),
            "normal_translation": normal_section,
            "chinese_translation": chinese_section,
        })
        restarted = _session_stub(tmp_path, running=False)
        restarted.current_queue_index = 2
        restarted.chinese_queue_index = 2
        main.App._restore_workspace_state(restarted)
        assert errors == []
        assert restarted.current_queue_index == -1
        assert restarted.chinese_queue_index == -1


def test_workspace_restore_rejects_invalid_queue_index_values_and_continues(tmp_path, monkeypatch):
    """R0960 D2: _parse_queue_index は bool 以外の int と整数文字列のみ受け付け、不正値でも後の復元処理が続く。"""
    paths, errors = _isolate_session_paths(tmp_path, monkeypatch)

    # 境界値：0→0、"3"→3、1.5→-1、1e309→-1、-5→-1、bool/不正文字列→-1
    assert main._parse_queue_index(0) == 0
    assert main._parse_queue_index("3") == 3
    assert main._parse_queue_index(1.5) == -1
    assert main._parse_queue_index(1e309) == -1
    assert main._parse_queue_index(-5) == -1
    assert main._parse_queue_index("-5") == -1
    assert main._parse_queue_index("1.5") == -1
    assert main._parse_queue_index("bad") == -1
    assert main._parse_queue_index(True) == -1
    assert main._parse_queue_index(False) == -1

    # 実 _restore_workspace_state 経路：不正値があっても止まらず、後続の中国語キュー位置やモデル設定まで復元される。
    for bad_index in (1.5, 1e309, -5, "bad"):
        main.core.save_json(paths["workspace"], {
            "schema_version": 3,
            "app_version": main.APP_VERSION,
            "data_root": str(tmp_path),
            "normal_translation": {"queue": [], "queue_index": bad_index},
            "chinese_translation": {"queue": [], "queue_index": "3"},
            "models": {"model": "restored-after-bad-index"},
        })
        restarted = _session_stub(tmp_path, running=False)
        restarted.current_queue_index = 9
        restarted.chinese_queue_index = -1
        main.App._restore_workspace_state(restarted)
        assert errors == []
        assert restarted.current_queue_index == -1
        assert restarted.chinese_queue_index == 3
        assert restarted.model_var.get() == "restored-after-bad-index"


def test_r1344_restore_reloads_glossary(tmp_path, monkeypatch):
    state = _workspace_status_stub(tmp_path)
    state.glossary_tree = object()
    loaded = []
    state.load_glossary_ui = lambda silent: loaded.append(state.glossary_path_var.get())
    workspace = tmp_path / "workspace.json"
    monkeypatch.setattr(main, "WORKSPACE_STATE_PATH", workspace)
    mine = str(tmp_path / "mine.json")
    main.core.save_json(workspace, {"glossary": {"path": mine}})
    main.App._restore_workspace_state(state)
    assert loaded == [mine]
    state._write_session_file = lambda **kwargs: None
    state._save_workspace_state = lambda reason: None
    state.progress_text = FakeVar("")
    other = str(tmp_path / "other.json")
    main.App.restore_session(state, {"settings": {"glossary": other}})
    assert loaded == [mine]
    assert state.glossary_path_var.get() == mine


def test_r1520_mod_counts(tmp_path, monkeypatch):
    root = tmp_path / "steamapps/workshop/content/394360"
    for name in ("meta", "both", "broken", "legacy", "empty", "config"):
        (root / name).mkdir(parents=True)
    for name in ("meta", "both"):
        (root / name / ".metadata").mkdir()
        (root / name / ".metadata/metadata.json").write_text("{}")
    (root / "both/localisation").mkdir()
    (root / "legacy/descriptor.mod").touch()
    (root / "config/settings.json").touch()
    monkeypatch.setattr(main.core, "discover_steam_libraries", lambda *a, **kw: [tmp_path])

    def discover():
        return main.core.discover_paradox_mod_locations(home=tmp_path)[0]

    row = discover()
    assert row["mod_count"] == 3
    assert row["default_count"] == 2
    original = main.core._existing_localization_dir

    def lookup(child):
        if child.name == "broken":
            raise PermissionError()
        return original(child)

    monkeypatch.setattr(main.core, "_existing_localization_dir", lookup)
    monkeypatch.setattr(Path, "iterdir", lambda p: iter([root / "broken", root / "legacy", root / "meta"]))
    row = discover()
    assert row["mod_count"] == 2
    assert row["default_count"] == 0


@pytest.mark.parametrize("legacy", [False, True])
def test_r1520_default_monitor(tmp_path, monkeypatch, legacy):
    from unittest.mock import Mock

    first, second = tmp_path / "metadata", tmp_path / "old"
    first.mkdir()
    second.mkdir()
    rows = [{"path": str(first), "mod_count": 0 if legacy else 1},
            {"path": str(second), "mod_count": 1}]
    if not legacy:
        rows[0]["default_count"] = 0
        rows[1]["default_count"] = 1
    monkeypatch.setattr(main, "SAVED_STEAM_ROOTS_PATH", tmp_path / "roots.json")
    tree = Mock()
    tree.get_children.return_value = ()
    tree.selection.return_value = ()
    tree.selection_set.side_effect = lambda iid: setattr(tree.selection, "return_value", (iid,))
    state = SimpleNamespace(events=queue.Queue(), discovered_mod_tree=tree, monitor_path_var=Mock(),
                            monitor_target_summary_var=Mock(), mod_discovery_status_var=Mock(),
                            _populate_mod_status_tree=Mock(), _refresh_operation_states=Mock(), after=Mock())
    for name in ("_poll_events", "_sync_monitor_targets_from_discovery_selection", "_set_monitor_targets"):
        setattr(state, name, getattr(main.App, name).__get__(state))
    state.events.put(("mod_locations_discovered", rows))
    state._poll_events()
    assert tree.selection() == ("loc_1",)
    assert state.monitor_target_paths == [str(second.resolve())]
