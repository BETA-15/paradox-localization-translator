"""R0960 続き: ログ・エラー報告・診断ZIP・制御文字入りAPIキー・認証付きURLの秘密漏えい防止試験。"""
from __future__ import annotations

import io
import json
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
import translator_core as core  # noqa: E402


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
        return cls(2026, 11, 30, 20, 30, 0, tzinfo=tz)


def _isolate_log_paths(tmp_path: Path, monkeypatch):
    log_root = tmp_path / "logs"
    error_root = log_root / "エラー"
    qa_root = log_root / "QA"
    diag_root = log_root / "診断"
    error_root.mkdir(parents=True, exist_ok=True)
    qa_root.mkdir(parents=True, exist_ok=True)
    diag_root.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(main, "DATA_ROOT", tmp_path)
    monkeypatch.setattr(main, "LOG_ROOT", log_root)
    monkeypatch.setattr(main, "ERROR_LOG_ROOT", error_root)
    monkeypatch.setattr(main, "QA_LOG_ROOT", qa_root)
    monkeypatch.setattr(main, "DIAGNOSTIC_LOG_ROOT", diag_root)
    monkeypatch.setattr(main, "SESSION_PATH", tmp_path / "設定" / "session.json")
    monkeypatch.setattr(main, "RESUME_STATE_PATH", tmp_path / "設定" / "resume_state.json")
    monkeypatch.setattr(main, "datetime", _FixedDateTime)
    return {
        "log_root": log_root,
        "error_root": error_root,
        "qa_root": qa_root,
        "diag_root": diag_root,
    }


def _collect_diag_zip(paths: dict, monkeypatch) -> Path:
    notices = []
    errors = []
    monkeypatch.setattr(main.messagebox, "showinfo", lambda _t, msg: notices.append(msg))
    monkeypatch.setattr(main.messagebox, "showerror", lambda _t, msg: errors.append(msg))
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
    expected_zip = paths["diag_root"] / "ParadoxLocalizationTranslator_diagnostics_20261130_203000.zip"
    assert expected_zip.exists()
    return expected_zip


def _preflight_stub(provider: str, url: str, model: str, api_key: str):
    alerts = []
    state = SimpleNamespace(
        _llm_preflight_request={
            "token": "tok-1",
            "context": "翻訳開始",
            "callback": None,
            "provider": provider,
            "url": url,
            "model": model,
            "api_key": api_key,
        },
        llm_preflight_thread=object(),
        _refresh_operation_states=lambda: None,
        _retry_llm_preflight=lambda: None,
        _show_llm_connection_alert=lambda *a, **kw: alerts.append((a, kw)),
    )
    return state, alerts


def test_control_char_api_key_preflight_and_translation_never_leak_secret(tmp_path, monkeypatch):
    """経路1: 改行・CR入りAPIキーで接続確認・翻訳本体が失敗しても、例外・errorsログ・error_report・診断ZIPに偽キーが無い。"""
    import socket

    paths = _isolate_log_paths(tmp_path, monkeypatch)
    # 外部通信ソケットは必ず遮断する（http.client.putheader はソケット接続前にヘッダ検証で ValueError を投げる）。
    monkeypatch.setattr(
        socket,
        "create_connection",
        lambda *a, **kw: (_ for _ in ()).throw(AssertionError("unexpected network socket")),
    )

    for provider, bad_key in (
        ("OpenAI", "sk-FAKE-NL1\nFAKE-NL2"),
        ("OpenAI", "sk-FAKE-CR1\rFAKE-CR2"),
        ("Anthropic", "sk-FAKE-ANTH1\nFAKE-ANTH2"),
        ("Gemini", "sk-FAKE-GEM1\r\nFAKE-GEM2"),
    ):
        with pytest.raises(ValueError) as exc_info:
            core.list_models(provider, "https://api.example.invalid/v1", timeout=2, api_key=bad_key)
        err_text = str(exc_info.value)
        for token in ("sk-FAKE-NL1", "FAKE-NL2", "sk-FAKE-CR1", "FAKE-CR2", "sk-FAKE-ANTH1", "FAKE-ANTH2", "sk-FAKE-GEM1", "FAKE-GEM2"):
            assert token not in err_text

        # 実接続確認のエラー記録経路（_apply_llm_preflight_error -> record_error）
        state, alerts = _preflight_stub(provider, "https://api.example.invalid/v1", "model-x", bad_key)
        main.App._apply_llm_preflight_error(state, {"token": "tok-1", "error": err_text})
        assert alerts

    # 翻訳本体実経路（run_translation -> process_file -> translate_batch -> call_llm_raw -> translation_error_report.json）
    src_dir = tmp_path / "ModControl" / "localization" / "english"
    out_dir = tmp_path / "out_control"
    src_dir.mkdir(parents=True, exist_ok=True)
    (src_dir / "events_l_english.yml").write_text('l_english:\n k1:0 "Hello world"\n', encoding="utf-8-sig")

    bad_trans_key = "sk-FAKE-TRANS1\nFAKE-TRANS2"
    result = core.run_translation(
        tmp_path / "ModControl",
        out_dir,
        "https://api.example.invalid/v1",
        "model-x",
        "japanese",
        workers=1,
        batch_size=5,
        auto_qa=False,
        provider="OpenAI",
        api_key=bad_trans_key,
        cache_path=tmp_path / "cache.json",
    )
    report_path = Path(result["error_report"])
    assert report_path.exists()
    report_text = report_path.read_text(encoding="utf-8")
    assert "sk-FAKE-TRANS1" not in report_text
    assert "FAKE-TRANS2" not in report_text

    # errors_*.log および診断 ZIP 全体にも偽キーが無いこと
    error_log = paths["error_root"] / "errors_20261130.log"
    assert error_log.exists()
    log_text = error_log.read_text(encoding="utf-8")
    for token in ("sk-FAKE-NL1", "FAKE-NL2", "sk-FAKE-CR1", "FAKE-CR2", "sk-FAKE-ANTH1", "FAKE-ANTH2", "sk-FAKE-GEM1", "FAKE-GEM2"):
        assert token not in log_text

    diag_zip = _collect_diag_zip(paths, monkeypatch)
    with zipfile.ZipFile(diag_zip, "r") as zf:
        for name in zf.namelist():
            content = zf.read(name).decode("utf-8", errors="replace")
            for token in ("sk-FAKE-NL1", "FAKE-NL2", "sk-FAKE-CR1", "FAKE-CR2", "sk-FAKE-ANTH1", "FAKE-ANTH2", "sk-FAKE-GEM1", "FAKE-GEM2"):
                assert token not in content


def test_normal_api_key_still_works_normally(monkeypatch):
    """経路1の対照: 制御文字のない通常キーではヘッダー生成・モデル一覧取得が従来どおり動く。"""
    normal_key = "sk-FAKE-NORMAL-KEY-1234"
    assert core._headers_for_provider("OpenAI", normal_key)["Authorization"] == f"Bearer {normal_key}"
    assert core._headers_for_provider("Anthropic", normal_key)["x-api-key"] == normal_key
    assert core._headers_for_provider("Gemini", normal_key)["x-goog-api-key"] == normal_key

    seen_headers = {}

    class _FakeResp(io.BytesIO):
        def __enter__(self):
            return self

        def __exit__(self, *_a):
            self.close()

    def fake_urlopen(req, timeout=5):
        seen_headers.update(dict(req.header_items()))
        return _FakeResp(json.dumps({"data": [{"id": "model-ok"}]}).encode("utf-8"))

    monkeypatch.setattr(core, "_urlopen", fake_urlopen)
    models = core.list_models("OpenAI", "https://api.example.invalid/v1", timeout=2, api_key=normal_key)
    assert models == ["model-ok"]
    assert seen_headers.get("Authorization") == f"Bearer {normal_key}"


def test_record_error_and_diagnostic_zip_redact_secrets_in_logs(tmp_path, monkeypatch):
    """経路2: record_error の書き込み直前と、診断ZIPのログ同梱で共通の伏せ処理が効く。"""
    paths = _isolate_log_paths(tmp_path, monkeypatch)

    # 1. record_error 書き込み直前の伏せ処理
    try:
        raise ValueError(
            "Invalid header value b'Bearer sk-FAKE-BEARER-1\\nTAIL' / "
            "x-api-key: sk-FAKE-ANTH-1 / x-goog-api-key=sk-FAKE-GEM-1 / "
            "https://alice:FAKE-LOG-PW1@api.example.invalid/v1 / "
            "nonnumeric port: 'FAKE-LOG-PW2@host'"
        )
    except ValueError as exc:
        main.record_error(
            "接続テスト",
            exc,
            detail="normal error detail Authorization: Bearer sk-FAKE-BEARER-2",
        )

    error_log = paths["error_root"] / "errors_20261130.log"
    written = error_log.read_text(encoding="utf-8")
    for secret in ("sk-FAKE-BEARER-1", "sk-FAKE-BEARER-2", "sk-FAKE-ANTH-1", "sk-FAKE-GEM-1", "FAKE-LOG-PW1", "FAKE-LOG-PW2"):
        assert secret not in written
    assert "[REDACTED]" in written
    assert "normal error detail" in written

    # 2. 既に秘密が書かれている過去ログ・QAログも、診断ZIP同梱時に伏せられ、元のログファイル自体は書き換えない
    legacy_log = paths["error_root"] / "errors_20261129.log"
    legacy_original = (
        "old line ok\n"
        "Invalid header value b'Bearer sk-FAKE-OLD-BEARER\\nMORE'\n"
        "x-api-key: sk-FAKE-OLD-ANTH\n"
        "x-goog-api-key: sk-FAKE-OLD-GEM\n"
        "url=https://bob:FAKE-OLD-PW@host/v1?model=x\n"
    )
    legacy_log.write_text(legacy_original, encoding="utf-8")
    qa_log = paths["qa_root"] / "qa_sample.txt"
    qa_original = "qa line ok\nAuthorization: Bearer sk-FAKE-QA-BEARER\n"
    qa_log.write_text(qa_original, encoding="utf-8")

    diag_zip = _collect_diag_zip(paths, monkeypatch)
    with zipfile.ZipFile(diag_zip, "r") as zf:
        legacy_zip_text = zf.read("logs/エラー/errors_20261129.log").decode("utf-8")
        qa_zip_text = zf.read("logs/QA/qa_sample.txt").decode("utf-8")
        for secret in ("sk-FAKE-OLD-BEARER", "sk-FAKE-OLD-ANTH", "sk-FAKE-OLD-GEM", "FAKE-OLD-PW"):
            assert secret not in legacy_zip_text
        assert "old line ok" in legacy_zip_text
        assert "sk-FAKE-QA-BEARER" not in qa_zip_text
        assert "qa line ok" in qa_zip_text

    # 元のログファイル自体は書き換わっていないこと
    assert legacy_log.read_text(encoding="utf-8") == legacy_original
    assert qa_log.read_text(encoding="utf-8") == qa_original


def test_control_char_api_key_same_fixed_error_from_env_and_ui_input(monkeypatch):
    """環境変数・画面入力のどちらから改行/CR入りキーが来ても、同じ固定文の ValueError になる。"""
    expected_msg = core.i18n.t("u9.api_key_control_chars")
    for provider, env_var in (
        ("OpenAI", "OPENAI_API_KEY"),
        ("Anthropic", "ANTHROPIC_API_KEY"),
        ("Gemini", "GEMINI_API_KEY"),
    ):
        for bad_sep in ("\n", "\r", "\r\n"):
            ui_key = f"sk-FAKE-UI1{bad_sep}FAKE-UI2"
            env_key = f"sk-FAKE-ENV1{bad_sep}FAKE-ENV2"
            monkeypatch.delenv(env_var, raising=False)
            with pytest.raises(ValueError) as ui_exc:
                core._headers_for_provider(provider, ui_key)
            monkeypatch.setenv(env_var, env_key)
            with pytest.raises(ValueError) as env_exc:
                core._headers_for_provider(provider, "")
            assert str(ui_exc.value) == expected_msg
            assert str(env_exc.value) == expected_msg
            assert str(ui_exc.value) == str(env_exc.value)
            for secret in ("sk-FAKE-UI1", "FAKE-UI2", "sk-FAKE-ENV1", "FAKE-ENV2"):
                assert secret not in str(ui_exc.value)
                assert secret not in str(env_exc.value)


def test_save_error_report_redacts_legacy_attempts_on_resave(tmp_path, monkeypatch):
    """追加(a): translation_error_report.json の過去 attempts に残った秘密も再保存時に伏せる。"""
    src_dir = tmp_path / "ModLegacyReport" / "localization" / "english"
    out_dir = tmp_path / "out_legacy_report"
    src_dir.mkdir(parents=True, exist_ok=True)
    out_dir.mkdir(parents=True, exist_ok=True)
    (src_dir / "events_l_english.yml").write_text('l_english:\n k1:0 "Hello"\n', encoding="utf-8-sig")

    legacy_report = out_dir / "translation_error_report.json"
    core.save_json(
        legacy_report,
        {
            "generated_at": "2026-11-29T10:00:00+0900",
            "input": str(tmp_path / "ModLegacyReport"),
            "output": str(out_dir),
            "interrupted": False,
            "encoding_recoveries": [],
            "file_errors": [
                {
                    "file": "events_l_english.yml",
                    "stage": "翻訳処理",
                    "error_type": "ValueError",
                    "message": "Invalid header value b'Bearer sk-FAKE-LEGACY-ATTEMPT\\nTAIL'",
                    "message_parts": [
                        {
                            "key": "u9.exception_detail",
                            "fields": {"detail": "x-api-key: sk-FAKE-LEGACY-ANTH"},
                        }
                    ],
                }
            ],
            "llm_failures": [
                {
                    "file": "events_l_english.yml",
                    "key": "k1",
                    "reason": "failed against https://user:FAKE-LEGACY-PW@host/v1",
                }
            ],
            "attempts": [
                {
                    "generated_at": "2026-11-29T10:00:00+0900",
                    "file_errors": [
                        {
                            "file": "events_l_english.yml",
                            "message": "Invalid header value b'Bearer sk-FAKE-LEGACY-ATTEMPT\\nTAIL'",
                            "message_parts": [
                                {
                                    "key": "u9.exception_detail",
                                    "fields": {"detail": "x-api-key: sk-FAKE-LEGACY-ANTH"},
                                }
                            ],
                        }
                    ],
                    "llm_failures": [
                        {
                            "file": "events_l_english.yml",
                            "key": "k1",
                            "reason": "failed against https://user:FAKE-LEGACY-PW@host/v1",
                        }
                    ],
                }
            ],
        },
    )

    monkeypatch.setattr(core, "translate_batch", lambda _u, _m, jobs, *_a, **_kw: ["こんにちは" for _ in jobs])
    result = core.run_translation(
        tmp_path / "ModLegacyReport",
        out_dir,
        "https://api.example.invalid/v1",
        "model-x",
        "japanese",
        workers=1,
        batch_size=5,
        auto_qa=False,
        provider="OpenAI",
        api_key="sk-FAKE-OK",
        cache_path=tmp_path / "cache_legacy.json",
    )
    saved_path = Path(result["error_report"])
    assert saved_path == legacy_report
    saved_text = saved_path.read_text(encoding="utf-8")
    for secret in ("sk-FAKE-LEGACY-ATTEMPT", "sk-FAKE-LEGACY-ANTH", "FAKE-LEGACY-PW"):
        assert secret not in saved_text
    saved_obj = json.loads(saved_text)
    assert len(saved_obj["attempts"]) == 2
    assert "[REDACTED]" in json.dumps(saved_obj["attempts"][0], ensure_ascii=False)
    assert saved_obj["attempts"][0]["llm_failures"][0]["key"] == "k1"


def test_portless_userinfo_url_never_leaks_password(tmp_path, monkeypatch):
    """経路4: ポート無しの user:pass@host でも例外文・errorsログ・error_report・診断ZIPにパスワードが残らない。"""
    import socket

    paths = _isolate_log_paths(tmp_path, monkeypatch)
    monkeypatch.setattr(
        socket,
        "create_connection",
        lambda *a, **kw: (_ for _ in ()).throw(AssertionError("unexpected network socket")),
    )

    for bad_url in (
        "http://user:FAKE-URL-PW1@host/v1",
        "user:FAKE-URL-PW2@host/v1",
    ):
        with pytest.raises(Exception) as exc_info:
            core.list_models("OpenAI", bad_url, timeout=2, api_key="sk-FAKE-OK")
        err_text = str(exc_info.value)
        assert "FAKE-URL-PW1" not in err_text
        assert "FAKE-URL-PW2" not in err_text
        assert isinstance(exc_info.value, ValueError)

        state, alerts = _preflight_stub("OpenAI", bad_url, "model-x", "sk-FAKE-OK")
        main.App._apply_llm_preflight_error(state, {"token": "tok-1", "error": err_text})
        assert alerts

    # 翻訳本体経路でも translation_error_report.json にパスワードが残らないこと
    src_dir = tmp_path / "ModUrl" / "localization" / "english"
    out_dir = tmp_path / "out_url"
    src_dir.mkdir(parents=True, exist_ok=True)
    (src_dir / "events_l_english.yml").write_text('l_english:\n k1:0 "Hello"\n', encoding="utf-8-sig")

    result = core.run_translation(
        tmp_path / "ModUrl",
        out_dir,
        "http://user:FAKE-URL-PW3@host/v1",
        "model-x",
        "japanese",
        workers=1,
        batch_size=5,
        auto_qa=False,
        provider="OpenAI",
        api_key="sk-FAKE-OK",
        cache_path=tmp_path / "cache_url.json",
    )
    report_text = Path(result["error_report"]).read_text(encoding="utf-8")
    assert "FAKE-URL-PW3" not in report_text

    # 通常の URL は従来どおり通ること（対照）
    assert core._base_url_for_provider("Ollama", "localhost:11434/v1") == "http://localhost:11434"
    assert core._base_url_for_provider("OpenAI", "https://api.example.invalid/v1") == "https://api.example.invalid/v1"

    # errors_*.log と診断 ZIP にもパスワードが残らないこと
    error_log_text = (paths["error_root"] / "errors_20261130.log").read_text(encoding="utf-8")
    for pw in ("FAKE-URL-PW1", "FAKE-URL-PW2", "FAKE-URL-PW3"):
        assert pw not in error_log_text

    diag_zip = _collect_diag_zip(paths, monkeypatch)
    with zipfile.ZipFile(diag_zip, "r") as zf:
        for name in zf.namelist():
            content = zf.read(name).decode("utf-8", errors="replace")
            for pw in ("FAKE-URL-PW1", "FAKE-URL-PW2", "FAKE-URL-PW3"):
                assert pw not in content
