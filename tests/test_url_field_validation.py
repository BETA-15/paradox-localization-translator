"""R0985=A: URL 欄の認証情報・非許可クエリを保存前に拒否し直前の有効値を維持する試験。"""
from __future__ import annotations

import json
import socket
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[1]
APP_DIR = ROOT / "app"
if str(APP_DIR) not in sys.path:
    sys.path.insert(0, str(APP_DIR))

import i18n  # noqa: E402
import main  # noqa: E402
import translator_core as core  # noqa: E402


class _FakeVar:
    def __init__(self, value=""):
        self._value = value

    def get(self):
        return self._value

    def set(self, value):
        self._value = value


def _isolate_all_paths(tmp_path: Path, monkeypatch):
    app_home = tmp_path / "設定"
    log_root = tmp_path / "logs"
    error_root = log_root / "エラー"
    app_home.mkdir(parents=True, exist_ok=True)
    error_root.mkdir(parents=True, exist_ok=True)
    paths = {
        "app_home": app_home,
        "prefs": app_home / "app_preferences.json",
        "profiles": app_home / "model_profiles.json",
        "workspace": app_home / "workspace_state.json",
        "session": app_home / "session.json",
        "resume": app_home / "resume_state.json",
        "resume_history": log_root / "resume_history.jsonl",
        "mod_classification": app_home / "mod_classification_cache.json",
        "mod_relation": app_home / "mod_relation_overrides.json",
        "stats": app_home / "model_stats.json",
        "output": tmp_path / "出力",
    }
    monkeypatch.setattr(main, "DATA_ROOT", tmp_path)
    monkeypatch.setattr(main, "APP_HOME", app_home)
    monkeypatch.setattr(main, "APP_PREFS_PATH", paths["prefs"])
    monkeypatch.setattr(main, "PROFILES_PATH", paths["profiles"])
    monkeypatch.setattr(main, "WORKSPACE_STATE_PATH", paths["workspace"])
    monkeypatch.setattr(main, "SESSION_PATH", paths["session"])
    monkeypatch.setattr(main, "RESUME_STATE_PATH", paths["resume"])
    monkeypatch.setattr(main, "RESUME_HISTORY_PATH", paths["resume_history"])
    monkeypatch.setattr(main, "MOD_CLASSIFICATION_CACHE_PATH", paths["mod_classification"])
    monkeypatch.setattr(main, "MOD_RELATION_OVERRIDES_PATH", paths["mod_relation"])
    monkeypatch.setattr(main, "STATS_PATH", paths["stats"])
    monkeypatch.setattr(main, "OUTPUT_ROOT", paths["output"])
    monkeypatch.setattr(main, "LOG_ROOT", log_root)
    monkeypatch.setattr(main, "ERROR_LOG_ROOT", error_root)
    monkeypatch.setattr(main, "CACHE_ROOT", tmp_path / "キャッシュ")
    monkeypatch.setattr(main, "BACKUP_ROOT", tmp_path / "バックアップ")
    monkeypatch.setattr(
        socket,
        "create_connection",
        lambda *a, **kw: (_ for _ in ()).throw(AssertionError("unexpected network socket")),
    )
    return paths


def _build_state(tmp_path: Path, prev_url: str, prev_mon_url: str):
    state = SimpleNamespace(
        ui_language="japanese",
        app_preferences={},
        model_profiles={},
        workspace_revision=1,
        provider_var=_FakeVar("OpenAI"),
        url_var=_FakeVar(prev_url),
        model_var=_FakeVar("model-x"),
        api_key_var=_FakeVar(""),
        preset_var=_FakeVar("CK3"),
        target_lang_var=_FakeVar("japanese"),
        batch_var=_FakeVar(40),
        workers_var=_FakeVar(1),
        performance_preset_var=_FakeVar("標準"),
        repair_var=_FakeVar(True),
        extra_rules_var=_FakeVar(""),
        normalize_spacing_var=_FakeVar(True),
        dual_var=_FakeVar(False),
        autoqa_var=_FakeVar(True),
        chinese_autoqa_var=_FakeVar(True),
        glossary_path_var=_FakeVar(str(tmp_path / "glossary.json")),
        profile_var=_FakeVar(""),
        close_action_var=_FakeVar("終了前に確認"),
        normal_input_var=_FakeVar(""),
        normal_output_var=_FakeVar(str(tmp_path / "out")),
        chinese_target_lang_var=_FakeVar("japanese"),
        chinese_input_var=_FakeVar(""),
        chinese_output_var=_FakeVar(str(tmp_path / "out_zh")),
        review_src_var=_FakeVar(""),
        review_dst_var=_FakeVar(""),
        diff_src_var=_FakeVar(""),
        diff_dst_var=_FakeVar(""),
        monitor_target_paths=[],
        monitor_interval_var=_FakeVar(15),
        monitor_use_llm_var=_FakeVar(True),
        monitor_check_translation_mods_var=_FakeVar(True),
        monitor_provider_var=_FakeVar("OpenAI"),
        monitor_url_var=_FakeVar(prev_mon_url),
        monitor_model_var=_FakeVar("monitor-m"),
        monitor_api_key_var=_FakeVar(""),
        monitor_connection_var=_FakeVar(""),
        monitor_llm_detail_var=_FakeVar(""),
        discovery_multi_select_var=_FakeVar(False),
        search_game_var=_FakeVar("Crusader Kings III"),
        search_query_var=_FakeVar(""),
        search_selected_mod_paths=[],
        progress_text=_FakeVar(""),
        queue_items=[],
        current_queue_index=-1,
        chinese_queue_items=[],
        chinese_queue_index=-1,
        _closing=False,
        notebook=SimpleNamespace(index=lambda *_a: 0, select=lambda *_a: "", tab=lambda *_a: ""),
        worker=None,
        controller=None,
        llm_preflight_thread=None,
        _llm_preflight_request=None,
        _last_valid_url=prev_url,
        _last_valid_monitor_url=prev_mon_url,
        _workspace_scalar=lambda var, default="": var.get() if var is not None else default,
        _workspace_selected_paths=lambda: [],
        refresh_profiles_ui=lambda: None,
        _refresh_queue_tree=lambda: None,
        _refresh_operation_states=lambda: None,
        _clear_log=lambda: None,
        _append_log=lambda *_a, **_kw: None,
        _ensure_isolated_item_output=lambda *_a, **_kw: None,
        progress={"value": 0},
        start_btn=SimpleNamespace(config=lambda **_kw: None),
        pause_btn=SimpleNamespace(config=lambda **_kw: None),
        stop_btn=SimpleNamespace(config=lambda **_kw: None),
        after=lambda *_a, **_kw: None,
    )
    state._collect_workspace_state = lambda reason="autosave": main.App._collect_workspace_state(state, reason)
    state._save_workspace_state = lambda reason="autosave": main.App._save_workspace_state(state, reason)
    state._save_llm_preferences = lambda **kw: main.App._save_llm_preferences(state, **kw)
    state._settings_dict = lambda: main.App._settings_dict(state)
    state._append_resume_history = lambda ev, data: main.App._append_resume_history(state, ev, data)
    state._write_session_file = lambda **kw: main.App._write_session_file(state, **kw)
    state.save_session = lambda **kw: main.App.save_session(state, **kw)
    state._checkpoint = lambda payload: main.App._checkpoint(state, payload)
    state._begin_llm_preflight = lambda ctx, cb: main.App._begin_llm_preflight(state, ctx, cb)
    state._launch_llm_preflight = lambda: None
    return state


def test_core_validate_endpoint_url_for_save_rules():
    """core の一元判定関数が userinfo と非許可クエリを拒否し、許可クエリのみ通す。"""
    assert hasattr(core, "validate_endpoint_url_for_save")
    prev_lang = i18n.get_ui_language()
    try:
        i18n.set_ui_language("japanese")
        for bad_url in (
            "https://u:K30@api.example.invalid/v1",
            "u:K30@api.example.invalid/v1",
            "//u:K30@api.example.invalid/v1",
            "http://u%3AK30%40api.example.invalid/v1",
            "https://api.example.invalid/v1?key=K31",
            "https://api.example.invalid/v1?model=x&token=K31",
            "https://api.example.invalid/v1?model=x;key=K31",
            "api.example.invalid/v1?api_key=K31",
            "https://api.example.invalid/v1?K31",
        ):
            with pytest.raises(ValueError) as exc_info:
                core.validate_endpoint_url_for_save(bad_url)
            msg = str(exc_info.value)
            assert "K30" not in msg and "K31" not in msg
            assert msg == i18n.t("u9.url_auth_not_allowed_on_save")

        # 対照: 許可クエリと通常URL・空文字は通る
        for good_url in (
            "",
            "http://localhost:11434",
            "https://api.example.invalid/v1",
            "https://api.example.invalid/v1?model=x&api_version=y",
            "https://api.example.invalid/v1?model=x&api-version=2024-01-01",
        ):
            assert core.validate_endpoint_url_for_save(good_url) == good_url

        # 11 言語すべてに案内キーが存在すること
        for lang in i18n.UI_LANGUAGES:
            text = i18n.t_lang(lang, "u9.url_auth_not_allowed_on_save")
            assert text != "u9.url_auth_not_allowed_on_save" and text.strip()
    finally:
        i18n.set_ui_language(prev_lang)


@pytest.mark.parametrize(
    "bad_url,secret_token",
    [
        ("https://u:K30@bad.example.invalid/v1", "K30"),
        ("https://bad.example.invalid/v1?key=K31", "K31"),
    ],
)
def test_all_five_persistence_paths_reject_bad_url_and_keep_previous_valid_value(
    tmp_path, monkeypatch, bad_url, secret_token
):
    """全5保存先で偽 userinfo / 偽クエリが一度も書かれず、直前の有効値が残る。"""
    paths = _isolate_all_paths(tmp_path, monkeypatch)
    prev_url = "https://prev.example.invalid/v1"
    prev_mon_url = "https://prev-mon.example.invalid/v1"
    state = _build_state(tmp_path, prev_url, prev_mon_url)

    shown_errors = []
    shown_infos = []
    monkeypatch.setattr(main.messagebox, "showerror", lambda _t, msg: shown_errors.append(msg))
    monkeypatch.setattr(main.messagebox, "showinfo", lambda _t, msg: shown_infos.append(msg))
    monkeypatch.setattr(main.simpledialog, "askstring", lambda *_a, **_kw: "prof1")

    # まず直前の有効値を全5保存先へ保存しておく
    assert main.App.apply_translation_settings_everywhere(state, silent=True) is True
    assert main.App.apply_monitor_settings(state, silent=True) is True
    main.App.save_current_profile(state)
    main.App._save_workspace_state(state, "initial")
    main.App.save_session(state, active=False)

    write_history = []
    orig_save_json = core.save_json

    def _spy_save_json(path, data):
        dumped = json.dumps(data, ensure_ascii=False)
        write_history.append((Path(path), dumped))
        return orig_save_json(path, data)

    monkeypatch.setattr(core, "save_json", _spy_save_json)

    # 1. URL欄の FocusOut / Enter 入口（翻訳・監視）
    state.url_var.set(bad_url)
    assert main.App._on_translation_url_commit(state)[1] is False
    assert state.url_var.get() == prev_url
    assert shown_errors and secret_token not in shown_errors[-1]

    state.monitor_url_var.set(bad_url)
    assert main.App._on_monitor_url_commit(state)[1] is False
    assert state.monitor_url_var.get() == prev_mon_url
    assert secret_token not in shown_errors[-1]

    # 2. 翻訳設定の適用 (app_preferences.json)
    state.url_var.set(bad_url)
    assert main.App.apply_translation_settings_everywhere(state, silent=False) is False
    assert state.url_var.get() == prev_url
    assert secret_token not in shown_errors[-1]

    # 3. 監視設定の適用 (app_preferences.json)
    state.monitor_url_var.set(bad_url)
    assert main.App.apply_monitor_settings(state, silent=False) is False
    assert state.monitor_url_var.get() == prev_mon_url
    assert secret_token not in shown_errors[-1]

    # 4. プロファイル保存（新規・別名・上書き、model_profiles.json）
    state.url_var.set(bad_url)
    assert main.App.save_current_profile(state) is False
    assert state.url_var.get() == prev_url
    assert secret_token not in shown_errors[-1]

    # 5. 入口で戻された直後の自動保存・セッション保存・checkpoint（workspace / session / resume）
    main.App._workspace_autosave_tick(state)
    ws_data = json.loads(paths["workspace"].read_text(encoding="utf-8"))
    assert ws_data["models"]["url"] == prev_url
    assert ws_data["monitor"]["url"] == prev_mon_url

    main.App.save_session(state, active=False)
    main.App._checkpoint(state, {"current_file": "a.yml"})

    # 6. 翻訳開始・事前確認（通常・中国語）: 拒否して止め、欄は書き換えず、どのファイルにも不正値を書かない
    state.url_var.set(bad_url)
    state.queue_items = [{"input": str(tmp_path / "ModA"), "output": str(tmp_path / "out" / "ModA")}]
    started = []
    monkeypatch.setattr(main.threading, "Thread", lambda *a, **kw: started.append((a, kw)) or SimpleNamespace(start=lambda: None))
    err_before = len(shown_errors)
    main.App._start_normal_selected(state, [0], _llm_ready=False)
    assert started == []
    assert len(shown_errors) > err_before and secret_token not in shown_errors[-1]
    assert state.url_var.get() == bad_url
    main.App._start_normal_selected(state, [0], _llm_ready=True)
    assert started == []
    assert state.url_var.get() == bad_url
    assert main.App._begin_llm_preflight(state, "ctx", lambda: None) is False
    assert state.url_var.get() == bad_url

    # すべての書き込み履歴および最終ファイルに拒否値が一度も書かれていないこと
    for written_path, dumped in write_history:
        assert secret_token not in dumped, f"rejected URL written to {written_path}"
    for key in ("prefs", "profiles", "workspace", "session", "resume"):
        raw = paths[key].read_text(encoding="utf-8")
        assert secret_token not in raw, key
    assert json.loads(paths["prefs"].read_text(encoding="utf-8"))["translation_llm"]["url"] == prev_url
    assert json.loads(paths["prefs"].read_text(encoding="utf-8"))["monitor_llm"]["url"] == prev_mon_url
    assert json.loads(paths["profiles"].read_text(encoding="utf-8"))["prof1"]["url"] == prev_url
    assert json.loads(paths["session"].read_text(encoding="utf-8"))["settings"]["url"] == prev_url
    assert json.loads(paths["resume"].read_text(encoding="utf-8"))["settings"]["url"] == prev_url


def test_allowlisted_query_url_is_saved_across_all_paths(tmp_path, monkeypatch):
    """対照: ?model=x&api_version=y を含むURLは全5保存先へ正常に保存される。"""
    paths = _isolate_all_paths(tmp_path, monkeypatch)
    good_url = "https://ok.example.invalid/v1?model=x&api_version=y"
    good_mon_url = "https://mon.example.invalid/v1?model=m&api-version=2024-02-01"
    state = _build_state(tmp_path, "https://prev.example.invalid/v1", "https://prev-mon.example.invalid/v1")

    errors = []
    monkeypatch.setattr(main.messagebox, "showerror", lambda _t, msg: errors.append(msg))
    monkeypatch.setattr(main.messagebox, "showinfo", lambda *_a, **_kw: None)
    monkeypatch.setattr(main.simpledialog, "askstring", lambda *_a, **_kw: "prof_ok")

    state.url_var.set(good_url)
    state.monitor_url_var.set(good_mon_url)
    assert main.App.apply_translation_settings_everywhere(state, silent=True) is True
    assert main.App.apply_monitor_settings(state, silent=True) is True
    main.App.save_current_profile(state)
    main.App._workspace_autosave_tick(state)
    main.App.save_session(state, active=False)

    assert errors == []
    assert json.loads(paths["prefs"].read_text(encoding="utf-8"))["translation_llm"]["url"] == good_url
    assert json.loads(paths["prefs"].read_text(encoding="utf-8"))["monitor_llm"]["url"] == good_mon_url
    assert json.loads(paths["profiles"].read_text(encoding="utf-8"))["prof_ok"]["url"] == good_url
    assert json.loads(paths["workspace"].read_text(encoding="utf-8"))["models"]["url"] == good_url
    assert json.loads(paths["workspace"].read_text(encoding="utf-8"))["monitor"]["url"] == good_mon_url
    assert json.loads(paths["session"].read_text(encoding="utf-8"))["settings"]["url"] == good_url
    assert json.loads(paths["resume"].read_text(encoding="utf-8"))["settings"]["url"] == good_url


def test_existing_files_with_secret_url_are_not_modified_on_startup_or_load(tmp_path, monkeypatch):
    """要件④: 既存の保存ファイルに K を含む URL があっても起動・読込で書き換えない。"""
    paths = _isolate_all_paths(tmp_path, monkeypatch)
    legacy_url = "https://u:K30@legacy.example.invalid/v1?key=K31"

    core.save_json(paths["prefs"], {
        "version": 2,
        "translation_llm": {"provider": "OpenAI", "url": legacy_url, "model": "m"},
        "monitor_llm": {"provider": "OpenAI", "url": legacy_url, "model": "m"},
    })
    core.save_json(paths["profiles"], {
        "old": {"label": "", "provider": "OpenAI", "url": legacy_url, "model": "m", "batch": 40, "workers": 1, "preset": "CK3"}
    })
    core.save_json(paths["workspace"], {
        "schema_version": 1,
        "saved_at_ns": 100,
        "models": {"provider": "OpenAI", "url": legacy_url, "model": "m"},
        "monitor": {"provider": "OpenAI", "url": legacy_url, "model": "m"},
    })
    core.save_json(paths["session"], {
        "schema_version": 1,
        "saved_at_ns": 100,
        "active": False,
        "restore_on_launch": False,
        "queue": [],
        "settings": {"provider": "OpenAI", "url": legacy_url, "model": "m"},
    })
    core.save_json(paths["resume"], {
        "schema_version": 1,
        "saved_at_ns": 100,
        "active": False,
        "restore_on_launch": False,
        "queue": [],
        "settings": {"provider": "OpenAI", "url": legacy_url, "model": "m"},
    })
    before = {k: paths[k].read_text(encoding="utf-8") for k in ("prefs", "profiles", "workspace", "session", "resume")}

    monkeypatch.setattr(main, "_collect_native_crash_reports", lambda: None)
    monkeypatch.setattr(main, "_mark_runtime_started", lambda: None)
    monkeypatch.setattr(main.faulthandler, "enable", lambda **_kw: None)
    monkeypatch.setattr(main.BaseTk, "__init__", lambda self: None)

    class _StopAfterLoad(Exception):
        pass

    class _DummyApp(main.App):
        def title(self, *_a, **_kw):
            raise _StopAfterLoad()

    writes = []
    orig_save_json = core.save_json
    monkeypatch.setattr(core, "save_json", lambda p, d: (writes.append(Path(p)), orig_save_json(p, d)))

    dummy = _DummyApp.__new__(_DummyApp)
    try:
        main.App.__init__(dummy)
    except _StopAfterLoad:
        pass
    finally:
        h = getattr(dummy, "_fatal_log_handle", None)
        if h is not None:
            h.close()

    # _restore_workspace_state と _load_resume_candidate の読込経路でも書き換えない
    state = _build_state(tmp_path, "https://prev.example.invalid/v1", "https://prev-mon.example.invalid/v1")
    state._refresh_chinese_queue_tree = lambda: None
    state._set_target_lang = lambda *_a, **_kw: None
    state.after_idle = lambda *_a, **_kw: None
    state.notebook = SimpleNamespace(index=lambda *_a: 0, tab=lambda *_a: "", select=lambda *_a: None)
    state.monitor_path_var = _FakeVar("")
    state.monitor_target_summary_var = _FakeVar("")
    state.mod_status_search_var = _FakeVar("")
    state._workspace_saved_at_ns = lambda: main.App._workspace_saved_at_ns(state)
    main.App._restore_workspace_state(state)
    main.App._load_resume_candidate(state)

    protected = {paths[k] for k in ("prefs", "profiles", "workspace", "session", "resume")}
    assert not (set(writes) & protected)
    for k in ("prefs", "profiles", "workspace", "session", "resume"):
        assert paths[k].read_text(encoding="utf-8") == before[k], k


def test_scheme_detection_uses_leading_scheme_only():
    """R0985 戻し(1): 先頭が ^[A-Za-z][A-Za-z0-9+.-]*:// のときだけ方式付きと判定する。"""
    # 方式なし URL のクエリ内に :// があっても authority を正しく取り出して拒否する
    for bad_url in (
        "u:K40@h?model=a://b",
        "h/p?x=https://u:K41@z",
        "//u:K40@h?model=a://b",
    ):
        with pytest.raises(ValueError) as exc_info:
            core.validate_endpoint_url_for_save(bad_url)
        assert "K40" not in str(exc_info.value) and "K41" not in str(exc_info.value)

    # 通信時判定（_base_url_for_provider）も同じ方式判定で u:K40@h?model=a://b を拒否する
    with pytest.raises(ValueError) as exc_info:
        core._base_url_for_provider("OpenAI", "u:K40@h?model=a://b")
    assert "K40" not in str(exc_info.value)

    # 方式なし＋許可クエリ値に :// があっても authority は h として正しく扱う
    ok_url = "h/p?model=https://example.com"
    assert core.validate_endpoint_url_for_save(ok_url) == ok_url
    assert core._base_url_for_provider("OpenAI", ok_url) == "https://h/p?model=https://example.com"


def test_legacy_loaded_urls_survive_autosave_and_model_fetch_while_new_edits_and_start_reject(
    tmp_path, monkeypatch
):
    """R0985 戻し(2)(3) a/c/d: 既存読込値は自動保存・モデル取得後保存で変えず、新規不正値と翻訳開始は拒否。"""
    import queue as queue_mod

    paths = _isolate_all_paths(tmp_path, monkeypatch)
    legacy_url = "https://u:K42@legacy.example.invalid/v1?key=K42Q"
    legacy_mon_url = "https://u:K43@legacy-mon.example.invalid/v1?key=K43Q"
    new_bad_url = "https://u:K44@evil.example.invalid/v1"
    new_bad_mon_url = "https://evil-mon.example.invalid/v1?token=K45"

    core.save_json(paths["prefs"], {
        "version": 2,
        "translation_llm": {"provider": "OpenAI", "url": legacy_url, "model": "m-old"},
        "monitor_llm": {"provider": "OpenAI", "url": legacy_mon_url, "model": "mon-old"},
    })
    core.save_json(paths["workspace"], {
        "schema_version": 3,
        "saved_at_ns": 100,
        "models": {"provider": "OpenAI", "url": legacy_url, "model": "m-old"},
        "monitor": {"provider": "OpenAI", "url": legacy_mon_url, "model": "mon-old"},
    })

    state = _build_state(tmp_path, "http://localhost:11434", "http://localhost:11434")
    state.app_preferences = core.load_json(paths["prefs"], {})
    state.events = queue_mod.Queue()
    state._poll_events = lambda: None
    state.monitor_path_var = _FakeVar("")
    state.monitor_target_summary_var = _FakeVar("")
    state.mod_status_search_var = _FakeVar("")
    state.chinese_target_display_var = _FakeVar("日本語")
    state._select_chinese_target_language = lambda: None
    state._refresh_chinese_queue_tree = lambda: None
    state._set_target_lang = lambda *_a, **_kw: None
    state.after_idle = lambda *_a, **_kw: None
    state.chinese_worker = None
    state.chinese_queue_items = [{"input": str(tmp_path / "ModZH"), "output": str(tmp_path / "out_zh" / "ModZH")}]

    errors = []
    monkeypatch.setattr(main.messagebox, "showerror", lambda _t, msg: errors.append(msg))
    monkeypatch.setattr(main.messagebox, "showinfo", lambda *_a, **_kw: None)

    # 起動時の workspace 復元で既存 URL を読み込む
    main.App._restore_workspace_state(state)
    assert state.url_var.get() == legacy_url
    assert state.monitor_url_var.get() == legacy_mon_url

    # (a-1) 起動15秒後の自動保存タイマー: 既存 URL は置き換えずそのまま保つ
    main.App._workspace_autosave_tick(state)
    ws_after_auto = json.loads(paths["workspace"].read_text(encoding="utf-8"))
    assert ws_after_auto["models"]["url"] == legacy_url
    assert ws_after_auto["monitor"]["url"] == legacy_mon_url

    # (a-2) モデル取得成功イベント（monitor_models -> _save_llm_preferences）: 既存 URL を変えない
    state.events.put(("monitor_models", ["m-new"]))
    main.App._poll_events(state)
    prefs_after_fetch = json.loads(paths["prefs"].read_text(encoding="utf-8"))
    assert prefs_after_fetch["translation_llm"]["url"] == legacy_url
    assert prefs_after_fetch["monitor_llm"]["url"] == legacy_mon_url
    ws_after_fetch = json.loads(paths["workspace"].read_text(encoding="utf-8"))
    assert ws_after_fetch["models"]["url"] == legacy_url
    assert ws_after_fetch["monitor"]["url"] == legacy_mon_url
    assert errors == []

    # (e) 翻訳開始・事前確認は既存の不正値であっても拒否して止める
    state.queue_items = [{"input": str(tmp_path / "ModA"), "output": str(tmp_path / "out" / "ModA")}]
    started = []
    monkeypatch.setattr(main.threading, "Thread", lambda *a, **kw: started.append((a, kw)) or SimpleNamespace(start=lambda: None))
    err_before = len(errors)
    main.App._start_normal_selected(state, [0], _llm_ready=False)
    assert started == []
    assert len(errors) > err_before and "K42" not in errors[-1]
    state.url_var.set(legacy_url)
    main.App._start_normal_selected(state, [0], _llm_ready=True)
    assert started == []
    state.url_var.set(legacy_url)
    assert main.App._begin_llm_preflight(state, "ctx", lambda: None) is False
    state.url_var.set(legacy_url)
    main.App._start_chinese_selected(state, [0], _llm_ready=True)
    assert started == []

    # (c) 利用者が別の不正値に変えて入口を通した場合は拒否し、直前の有効値へ戻す
    state.url_var.set(new_bad_url)
    assert main.App.apply_translation_settings_everywhere(state, silent=False) is False
    assert "K44" not in state.url_var.get()
    assert errors and "K44" not in errors[-1]
    assert "K44" not in paths["prefs"].read_text(encoding="utf-8")
    assert "K44" not in paths["workspace"].read_text(encoding="utf-8")

    state.monitor_url_var.set(new_bad_mon_url)
    assert main.App.apply_monitor_settings(state, silent=False) is False
    assert "K45" not in state.monitor_url_var.get()
    assert "K45" not in errors[-1]
    assert "K45" not in paths["prefs"].read_text(encoding="utf-8")


def test_legacy_resume_decline_and_profile_bulk_resave_preserve_legacy_urls(tmp_path, monkeypatch):
    """R0985 戻し(2)(3) b: 旧 resume 復元辞退・旧プロフィールを含む一括保存で旧値が変わらない。"""
    paths = _isolate_all_paths(tmp_path, monkeypatch)
    legacy_resume_url = "https://u:K46@resume.example.invalid/v1?key=K46Q"
    legacy_prof_url = "https://u:K47@profile.example.invalid/v1?key=K47Q"
    good_url = "https://ok.example.invalid/v1"

    core.save_json(paths["resume"], {
        "schema_version": 1,
        "saved_at_ns": 200,
        "active": True,
        "restore_on_launch": True,
        "queue": [{"input": "ModOld"}],
        "settings": {"provider": "OpenAI", "url": legacy_resume_url, "model": "m"},
    })
    core.save_json(paths["profiles"], {
        "legacy_prof": {
            "label": "old",
            "provider": "OpenAI",
            "url": legacy_prof_url,
            "model": "m",
            "batch": 40,
            "workers": 1,
            "preset": "CK3",
        },
        "other_prof": {
            "label": "other",
            "provider": "OpenAI",
            "url": good_url,
            "model": "m2",
            "batch": 40,
            "workers": 1,
            "preset": "CK3",
        },
    })

    state = _build_state(tmp_path, good_url, good_url)
    state.model_profiles = core.load_json(paths["profiles"], {})
    state.profile_tree = SimpleNamespace(selection=lambda: ("other_prof",))

    monkeypatch.setattr(main.messagebox, "askyesno", lambda *_a, **_kw: True)
    monkeypatch.setattr(main.messagebox, "showinfo", lambda *_a, **_kw: None)
    monkeypatch.setattr(main.messagebox, "showerror", lambda *_a, **_kw: None)
    monkeypatch.setattr(main.simpledialog, "askstring", lambda *_a, **_kw: "new_prof")

    # 1. 旧 resume の復元辞退: active/restore_on_launch だけ落ち、旧 URL は変わらない
    main.App._disable_resume_offer(state)
    resume_after = json.loads(paths["resume"].read_text(encoding="utf-8"))
    assert resume_after["active"] is False
    assert resume_after["restore_on_launch"] is False
    assert resume_after["settings"]["url"] == legacy_resume_url

    # 2. 旧プロフィールを含む一括再保存（新規追加・別項目削除）でも旧プロフィールの URL が変わらない
    assert main.App.save_current_profile(state) is True
    profs_after_add = json.loads(paths["profiles"].read_text(encoding="utf-8"))
    assert profs_after_add["legacy_prof"]["url"] == legacy_prof_url
    assert profs_after_add["new_prof"]["url"] == good_url

    main.App.delete_profile(state)
    profs_after_del = json.loads(paths["profiles"].read_text(encoding="utf-8"))
    assert profs_after_del["legacy_prof"]["url"] == legacy_prof_url
    assert "other_prof" not in profs_after_del


def test_legacy_profile_with_bad_url_is_rejected_whole_without_mixing_settings(
    tmp_path, monkeypatch
):
    """R0985 3回目戻し (a): 不正 URL を含む旧プロフィールは丸ごと適用せず接続設定とファイルを保ち、記憶機構も撤去済み。"""
    assert not hasattr(main, "_is_loaded_legacy_url")
    assert not hasattr(main, "_legacy_url_store")

    paths = _isolate_all_paths(tmp_path, monkeypatch)
    prev_url = "https://prev.example.invalid/v1"
    legacy_a_url = "https://u:K50@legacy-a.example.invalid/v1?key=K50Q"

    core.save_json(paths["profiles"], {
        "A": {
            "label": "legacy A",
            "provider": "Anthropic",
            "url": legacy_a_url,
            "model": "claude-legacy",
            "batch": 99,
            "workers": 4,
            "preset": "EU4",
        }
    })
    profiles_before = paths["profiles"].read_text(encoding="utf-8")

    state = _build_state(tmp_path, prev_url, prev_url)
    state.provider_var.set("OpenAI")
    state.model_var.set("model-x")
    state.batch_var.set(40)
    state.workers_var.set(1)
    state.preset_var.set("CK3")
    state.profile_var.set("current_prof")
    state.model_profiles = core.load_json(paths["profiles"], {})
    state._swap_api_key_for_provider = lambda: None
    state.refresh_models = lambda: None

    errors = []
    monkeypatch.setattr(main.messagebox, "showerror", lambda _t, msg: errors.append(msg))
    monkeypatch.setattr(main.messagebox, "showinfo", lambda *_a, **_kw: None)

    # 旧プロフィール A を適用しようとすると拒否され、案内が出て、接続設定一式が一切変わらない
    assert main.App._apply_profile(state, "A") is False
    assert errors and "K50" not in errors[-1]
    assert errors[-1] == i18n.t("u9.url_auth_not_allowed_on_save")
    assert state.provider_var.get() == "OpenAI"
    assert state.url_var.get() == prev_url
    assert state.model_var.get() == "model-x"
    assert state.batch_var.get() == 40
    assert state.workers_var.get() == 1
    assert state.preset_var.get() == "CK3"
    assert state.profile_var.get() == "current_prof"
    # プロフィールのファイルは触らない
    assert paths["profiles"].read_text(encoding="utf-8") == profiles_before


def test_data_root_switch_without_copy_does_not_leak_legacy_urls_to_new_root(
    tmp_path, monkeypatch
):
    """R0985 2回目戻し (b): 保存先 X で旧値読込→コピー辞退で Y へ切替→Y に K が書かれず X は不変。"""
    orig_root = main.DATA_ROOT
    root_x = tmp_path / "root_x"
    root_y = tmp_path / "root_y"
    root_x.mkdir(parents=True, exist_ok=True)
    root_y.mkdir(parents=True, exist_ok=True)

    monkeypatch.setattr(
        socket,
        "create_connection",
        lambda *a, **kw: (_ for _ in ()).throw(AssertionError("unexpected network socket")),
    )
    monkeypatch.setattr(main, "_save_data_root_preference", lambda *_a, **_kw: None)
    monkeypatch.setattr(main, "_organize_existing_logs", lambda *_a, **_kw: None)
    monkeypatch.setattr(main.messagebox, "showinfo", lambda *_a, **_kw: None)
    monkeypatch.setattr(main.messagebox, "showerror", lambda *_a, **_kw: None)

    legacy_url = "https://u:K51@rootx.example.invalid/v1?key=K51Q"
    legacy_mon_url = "https://u:K52@rootx-mon.example.invalid/v1?key=K52Q"

    try:
        main._configure_data_root(root_x)
        x_prefs = main.APP_PREFS_PATH
        x_ws = main.WORKSPACE_STATE_PATH
        core.save_json(x_prefs, {
            "version": 2,
            "translation_llm": {"provider": "OpenAI", "url": legacy_url, "model": "m"},
            "monitor_llm": {"provider": "OpenAI", "url": legacy_mon_url, "model": "mon"},
        })
        core.save_json(x_ws, {
            "schema_version": 3,
            "saved_at_ns": 100,
            "models": {"provider": "OpenAI", "url": legacy_url, "model": "m"},
            "monitor": {"provider": "OpenAI", "url": legacy_mon_url, "model": "mon"},
        })
        x_prefs_before = x_prefs.read_text(encoding="utf-8")
        x_ws_before = x_ws.read_text(encoding="utf-8")

        state = _build_state(root_x, "http://localhost:11434", "http://localhost:11434")
        state.app_preferences = core.load_json(x_prefs, {})
        state.data_root_var = _FakeVar(str(root_x))
        state.monitor_path_var = _FakeVar("")
        state.monitor_target_summary_var = _FakeVar("")
        state.mod_status_search_var = _FakeVar("")
        state.chinese_target_display_var = _FakeVar("日本語")
        state._select_chinese_target_language = lambda: None
        state._refresh_chinese_queue_tree = lambda: None
        state._set_target_lang = lambda *_a, **_kw: None
        state.after_idle = lambda *_a, **_kw: None
        state._restore_shared_mod_state_cache = lambda: None
        state._restore_cached_mod_status = lambda: None
        state._restore_diagnostic_state = lambda: None
        state._refresh_backup_restore_entries = lambda: None

        # X で不正な既存値を読み込む
        main.App._restore_workspace_state(state)
        assert state.url_var.get() == legacy_url
        assert state.monitor_url_var.get() == legacy_mon_url

        # コピーを辞退して保存先 Y へ切替: メモリ上の不正 URL は既定 URL へ戻される
        state.chinese_queue_items = [{"cache": str(root_x / "cache"), "output": str(root_x / "out"),
                                      "previous_cache": str(tmp_path / "external")}]
        main.App._apply_data_root_change(state, str(root_x), str(root_y), False, "", [])
        assert state.chinese_queue_items == [{"cache": str(root_y.resolve() / "cache"),
                                              "output": str(root_y.resolve() / "out"),
                                              "previous_cache": str(tmp_path / "external")}]
        assert main.DATA_ROOT.resolve() == root_y.resolve()
        assert state.url_var.get() == core.default_url_for_provider("OpenAI")
        assert state.monitor_url_var.get() == core.default_url_for_provider("OpenAI")

        # Y で自動保存・設定保存・セッション保存を実行
        main.App._workspace_autosave_tick(state)
        main.App._save_llm_preferences(state)
        main.App._write_session_file(state, active=False, restore_on_launch=False)

        # Y のどのファイルにも K51・K52 が書かれていないこと
        y_files = list(root_y.rglob("*.json"))
        assert y_files
        for f in y_files:
            content = f.read_text(encoding="utf-8")
            assert "K51" not in content and "K52" not in content, f

        # X のファイルは一切変わらないこと
        assert x_prefs.read_text(encoding="utf-8") == x_prefs_before
        assert x_ws.read_text(encoding="utf-8") == x_ws_before
    finally:
        main._configure_data_root(orig_root)


def test_workspace_legacy_url_does_not_bleed_into_preferences_and_keeps_both_files(
    tmp_path, monkeypatch
):
    """R0985 訂正 (f): workspace に不正 URL・設定に正当 URL を置いて自動保存・モデル取得後保存を通しても写らず置き換わらない。"""
    import queue as queue_mod

    paths = _isolate_all_paths(tmp_path, monkeypatch)
    ws_bad_url = "https://u:K60@ws-legacy.example.invalid/v1?key=K60Q"
    ws_bad_mon_url = "https://u:K61@ws-mon.example.invalid/v1?key=K61Q"
    prefs_good_url = "https://good-prefs.example.invalid/v1"
    prefs_good_mon_url = "https://good-mon-prefs.example.invalid/v1"

    core.save_json(paths["prefs"], {
        "version": 2,
        "translation_llm": {"provider": "OpenAI", "url": prefs_good_url, "model": "m-prefs"},
        "monitor_llm": {"provider": "OpenAI", "url": prefs_good_mon_url, "model": "mon-prefs"},
    })
    core.save_json(paths["workspace"], {
        "schema_version": 3,
        "saved_at_ns": 100,
        "models": {"provider": "OpenAI", "url": ws_bad_url, "model": "m-ws"},
        "monitor": {"provider": "OpenAI", "url": ws_bad_mon_url, "model": "mon-ws"},
    })

    state = _build_state(tmp_path, prefs_good_url, prefs_good_mon_url)
    state.app_preferences = core.load_json(paths["prefs"], {})
    state.events = queue_mod.Queue()
    state._poll_events = lambda: None
    state.monitor_path_var = _FakeVar("")
    state.monitor_target_summary_var = _FakeVar("")
    state.mod_status_search_var = _FakeVar("")
    state.chinese_target_display_var = _FakeVar("日本語")
    state._select_chinese_target_language = lambda: None
    state._refresh_chinese_queue_tree = lambda: None
    state._set_target_lang = lambda *_a, **_kw: None
    state.after_idle = lambda *_a, **_kw: None

    errors = []
    monkeypatch.setattr(main.messagebox, "showerror", lambda _t, msg: errors.append(msg))
    monkeypatch.setattr(main.messagebox, "showinfo", lambda *_a, **_kw: None)

    # 起動時の workspace 復元で ws_bad_url を画面・メモリへ読み込む
    main.App._restore_workspace_state(state)
    assert state.url_var.get() == ws_bad_url
    assert state.monitor_url_var.get() == ws_bad_mon_url

    # 自動保存タイマー・モデル取得成功イベントを実際に通す
    main.App._workspace_autosave_tick(state)
    state.events.put(("monitor_models", ["m-fetched"]))
    main.App._poll_events(state)

    # 設定ファイルは元の正当 URL のまま（K60/K61 が写らない）
    prefs_after = json.loads(paths["prefs"].read_text(encoding="utf-8"))
    assert prefs_after["translation_llm"]["url"] == prefs_good_url
    assert prefs_after["monitor_llm"]["url"] == prefs_good_mon_url
    assert "K60" not in paths["prefs"].read_text(encoding="utf-8")
    assert "K61" not in paths["prefs"].read_text(encoding="utf-8")
    # ほかの欄（取得されたモデル名）は普通に書かれる
    assert prefs_after["monitor_llm"]["model"] == "m-fetched"

    # workspace ファイルは元の不正 URL のまま（置き換わらない）
    ws_after = json.loads(paths["workspace"].read_text(encoding="utf-8"))
    assert ws_after["models"]["url"] == ws_bad_url
    assert ws_after["monitor"]["url"] == ws_bad_mon_url

    # 自動保存でメモリ・画面の値は変えない（そして翻訳開始・事前確認は拒否で止まる）
    assert state.url_var.get() == ws_bad_url
    assert state.monitor_url_var.get() == ws_bad_mon_url
    assert main.App._begin_llm_preflight(state, "ctx", lambda: None) is False
    assert errors and "K60" not in errors[-1]


def test_newly_created_files_and_unsaved_edits_never_write_rejected_url(
    tmp_path, monkeypatch
):
    """R0985 訂正 (g): 新規作成される session/resume 等と未確定編集中の自動保存で不正 URL が一度も書かれない。"""
    paths = _isolate_all_paths(tmp_path, monkeypatch)
    prev_url = "https://prev.example.invalid/v1"
    bad_url = "https://u:K62@evil.example.invalid/v1?token=K63"

    state = _build_state(tmp_path, prev_url, prev_url)
    # 既存の workspace だけ有効値で保存済み。session / resume / prefs はまだ存在しない（新規作成）
    main.App._save_workspace_state(state, "initial")
    assert not paths["session"].exists()
    assert not paths["resume"].exists()
    assert not paths["prefs"].exists()

    write_history = []
    orig_save_json = core.save_json

    def _spy_save_json(path, data):
        dumped = json.dumps(data, ensure_ascii=False)
        write_history.append((Path(path), dumped))
        return orig_save_json(path, data)

    monkeypatch.setattr(core, "save_json", _spy_save_json)

    # 入口を通さずに欄へ直接不正値が入った状態で各種保存が走る
    state.url_var.set(bad_url)
    state.monitor_url_var.set(bad_url)
    main.App._workspace_autosave_tick(state)
    main.App._save_llm_preferences(state)
    main.App.save_session(state, active=False)
    main.App._checkpoint(state, {"current_file": "a.yml"})

    for written_path, dumped in write_history:
        assert "K62" not in dumped and "K63" not in dumped, f"rejected URL written to {written_path}"
    assert json.loads(paths["workspace"].read_text(encoding="utf-8"))["models"]["url"] == prev_url
    assert json.loads(paths["workspace"].read_text(encoding="utf-8"))["monitor"]["url"] == prev_url
    assert json.loads(paths["prefs"].read_text(encoding="utf-8"))["translation_llm"]["url"] == core.default_url_for_provider("OpenAI")
    assert json.loads(paths["session"].read_text(encoding="utf-8"))["settings"]["url"] == core.default_url_for_provider("OpenAI")
    assert json.loads(paths["resume"].read_text(encoding="utf-8"))["settings"]["url"] == core.default_url_for_provider("OpenAI")


def test_unmodified_focus_and_start_rejection_preserve_legacy_url_and_edits_restore_focus_in(
    tmp_path, monkeypatch
):
    """R0985 4回目戻し (a)(b)(c): 未編集 FocusOut・開始/事前確認拒否で欄もディスクも変えず、別不正値編集は FocusIn 値へ戻す。"""
    paths = _isolate_all_paths(tmp_path, monkeypatch)
    legacy_url = "https://u:K70@legacy-focus.example.invalid/v1?key=K70Q"
    legacy_mon_url = "https://u:K71@legacy-mon-focus.example.invalid/v1?key=K71Q"
    other_bad_url = "https://u:K72@other-bad.example.invalid/v1"
    other_bad_mon_url = "https://other-bad-mon.example.invalid/v1?token=K73"

    core.save_json(paths["workspace"], {
        "schema_version": 3,
        "saved_at_ns": 100,
        "models": {"provider": "OpenAI", "url": legacy_url, "model": "m-old"},
        "monitor": {"provider": "OpenAI", "url": legacy_mon_url, "model": "mon-old"},
    })

    state = _build_state(tmp_path, "http://localhost:11434", "http://localhost:11434")
    state.monitor_path_var = _FakeVar("")
    state.monitor_target_summary_var = _FakeVar("")
    state.mod_status_search_var = _FakeVar("")
    state.chinese_target_display_var = _FakeVar("日本語")
    state._select_chinese_target_language = lambda: None
    state._refresh_chinese_queue_tree = lambda: None
    state._set_target_lang = lambda *_a, **_kw: None
    state.after_idle = lambda *_a, **_kw: None
    state.chinese_worker = None
    state.queue_items = [{"input": str(tmp_path / "ModA"), "output": str(tmp_path / "out" / "ModA")}]
    state.chinese_queue_items = [{"input": str(tmp_path / "ModZH"), "output": str(tmp_path / "out_zh" / "ModZH")}]

    errors = []
    monkeypatch.setattr(main.messagebox, "showerror", lambda _t, msg: errors.append(msg))
    monkeypatch.setattr(main.messagebox, "showinfo", lambda *_a, **_kw: None)
    started = []
    monkeypatch.setattr(main.threading, "Thread", lambda *a, **kw: started.append((a, kw)) or SimpleNamespace(start=lambda: None))

    main.App._restore_workspace_state(state)
    assert state.url_var.get() == legacy_url
    assert state.monitor_url_var.get() == legacy_mon_url

    # (a) 欄に入って何もせず離れる（FocusIn -> FocusOut/Return）-> 検査せず欄・自動保存とも元のまま
    main.App._on_translation_url_focus_in(state)
    main.App._on_translation_url_commit(state)
    main.App._on_monitor_url_focus_in(state)
    main.App._on_monitor_url_commit(state)
    assert errors == []
    assert state.url_var.get() == legacy_url
    assert state.monitor_url_var.get() == legacy_mon_url
    main.App._workspace_autosave_tick(state)
    ws_after_a = json.loads(paths["workspace"].read_text(encoding="utf-8"))
    assert ws_after_a["models"]["url"] == legacy_url
    assert ws_after_a["monitor"]["url"] == legacy_mon_url

    # (b) 同じ状態で翻訳開始・事前確認 -> 拒否で止まる・欄の値もメモリも元のまま・自動保存も元のまま
    state.queue_items = [{"input": str(tmp_path / "ModA"), "output": str(tmp_path / "out" / "ModA")}]
    state.chinese_queue_items = [{"input": str(tmp_path / "ModZH"), "output": str(tmp_path / "out_zh" / "ModZH")}]
    last_before = state._last_valid_url
    main.App._start_normal_selected(state, [0], _llm_ready=False)
    main.App._start_normal_selected(state, [0], _llm_ready=True)
    main.App._start_chinese_selected(state, [0], _llm_ready=True)
    assert main.App._begin_llm_preflight(state, "ctx", lambda: None) is False
    assert started == []
    assert len(errors) >= 4
    assert all("K70" not in msg for msg in errors)
    assert state.url_var.get() == legacy_url
    assert state._last_valid_url == last_before
    main.App._workspace_autosave_tick(state)
    ws_after_b = json.loads(paths["workspace"].read_text(encoding="utf-8"))
    assert ws_after_b["models"]["url"] == legacy_url

    # (c) 既存の不正値の欄に入って別の不正値に編集 -> 拒否 -> 欄は FocusIn 時の既存不正値に戻る -> 自動保存でディスク不変
    main.App._on_translation_url_focus_in(state)
    state.url_var.set(other_bad_url)
    assert main.App._on_translation_url_commit(state)[1] is False
    assert state.url_var.get() == legacy_url
    assert "K72" not in errors[-1]

    main.App._on_monitor_url_focus_in(state)
    state.monitor_url_var.set(other_bad_mon_url)
    assert main.App._on_monitor_url_commit(state)[1] is False
    assert state.monitor_url_var.get() == legacy_mon_url
    assert "K73" not in errors[-1]

    main.App._workspace_autosave_tick(state)
    ws_text = paths["workspace"].read_text(encoding="utf-8")
    assert "K72" not in ws_text and "K73" not in ws_text
    ws_after_c = json.loads(ws_text)
    assert ws_after_c["models"]["url"] == legacy_url
    assert ws_after_c["monitor"]["url"] == legacy_mon_url
