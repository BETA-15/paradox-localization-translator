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


def _write_log(path: Path, data: bytes) -> bytes:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return data


def test_diagnostic_zip_decodes_or_skips_logs_per_file(tmp_path, monkeypatch):
    """停止1: UTF-16/BOM は復号して伏せ、NUL・不正バイト・巨大・読めないログは中身を入れず理由付きで見送る。"""
    import os

    paths = _isolate_log_paths(tmp_path, monkeypatch)
    err = paths["error_root"]
    assert getattr(main, "DIAGNOSTIC_LOG_MAX_BYTES", None) == 5 * 1024 * 1024
    monkeypatch.setattr(main, "DIAGNOSTIC_LOG_MAX_BYTES", 400, raising=False)

    originals = {}
    # 陰性対照：普通の UTF-8 ログはそのまま入る
    originals["plain.log"] = _write_log(err / "plain.log", "plain line ok\n翻訳文 k1 Hello\n".encode("utf-8"))
    originals["bom8.log"] = _write_log(
        err / "bom8.log", b"\xef\xbb\xbf" + "bom8 line ok\nx-api-key: sk-FAKE-BOM8\n".encode("utf-8")
    )
    for name, bom, enc in (("u16le.log", b"\xff\xfe", "utf-16-le"), ("u16be.log", b"\xfe\xff", "utf-16-be")):
        originals[name] = _write_log(
            err / name, bom + f"u16 line ok\nAuthorization: Bearer sk-FAKE-U16-{enc}\n".encode(enc)
        )
    originals["nul.log"] = _write_log(err / "nul.log", b"nul line\x00\x01 x-api-key: sk-FAKE-NUL\n")
    # BOM 無しの UTF-16 は NUL を含むバイナリとして見送る
    originals["u16nobom.log"] = _write_log(err / "u16nobom.log", "x-api-key: sk-FAKE-NOBOM\n".encode("utf-16-le"))
    originals["badutf.log"] = _write_log(err / "badutf.log", b"bad \xe3\x28 x-api-key: sk-FAKE-BADUTF\n")
    originals["big.log"] = _write_log(err / "big.log", b"x-api-key: sk-FAKE-BIG\n" + b"a" * 400)
    originals["native_crash_reports/app.ips"] = _write_log(
        err / "native_crash_reports" / "app.ips",
        b'{"app_name":"ParadoxLocalizationTranslator"}\nips line ok\nAuthorization: Bearer sk-FAKE-IPS\n',
    )
    locked = err / "locked.log"
    _write_log(locked, b"x-api-key: sk-FAKE-LOCKED\n")
    os.chmod(locked, 0)
    try:
        if os.access(locked, os.R_OK):
            pytest.skip("読めないファイルを作れない環境（root など）")
        diag_zip = _collect_diag_zip(paths, monkeypatch)
    finally:
        os.chmod(locked, 0o600)

    fakes = ("BOM8", "U16-utf-16-le", "U16-utf-16-be", "NUL", "NOBOM", "BADUTF", "BIG", "IPS", "LOCKED")
    with zipfile.ZipFile(diag_zip, "r") as zf:
        names = set(zf.namelist())
        members = {name: zf.read(name) for name in names}
    for name, data in members.items():
        assert b"\x00" not in data, name
        assert "\ufffd" not in data.decode("utf-8"), name
        for fake in fakes:
            secret = f"sk-FAKE-{fake}"
            for enc in ("utf-8", "utf-16-le", "utf-16-be"):
                assert secret.encode(enc) not in data, (name, secret, enc)

    base = "logs/エラー/"
    assert members[base + "plain.log"].decode("utf-8") == "plain line ok\n翻訳文 k1 Hello\n"
    assert members[base + "bom8.log"].decode("utf-8") == "bom8 line ok\nx-api-key: [REDACTED]\n"
    for name in ("u16le.log", "u16be.log"):
        assert members[base + name].decode("utf-8") == "u16 line ok\nAuthorization: [REDACTED]\n"
    ips_text = members[base + "native_crash_reports/app.ips"].decode("utf-8")
    assert "ips line ok" in ips_text and "Authorization: [REDACTED]" in ips_text

    skipped = json.loads(members["diagnostics.json"].decode("utf-8"))["skipped_logs"]
    assert sorted((item["path"], item["reason"]) for item in skipped) == [
        (base + "badutf.log", "undecodable"),
        (base + "big.log", "too_large"),
        (base + "locked.log", "unreadable"),
        (base + "nul.log", "binary"),
        (base + "u16nobom.log", "binary"),
    ]
    for path, _reason in ((item["path"], item["reason"]) for item in skipped):
        assert path not in names

    # 元のログは書き換えない
    for name, data in originals.items():
        assert (err / name).read_bytes() == data


@pytest.mark.parametrize(
    "bad_url",
    [
        "http://user%3AFAKE-ENC-PW%40host/v1",
        "http://user%3aFAKE-ENC-PW%40host:8080/v1",
        "http://FAKE-ENC-PW%40host/v1",
        "user%3AFAKE-ENC-PW%40host/v1",
        "http://user:FAKE-ENC-PW@host/v1",
        "http://host%3A8080/v1",
        "http://ho st:8080/v1",
        "http://ho\tst:8080/v1",
        "http://ho%0Ast:8080/v1",
        "http://ho%20st:8080/v1",
        "http://ho\x7fst:8080/v1",
    ],
)
def test_base_url_rejects_authority_as_transport_decodes_it(bad_url, monkeypatch):
    """停止2: urllib の Request が復号して使うホスト表現で判定し、%40・%3A・空白・制御文字を固定文で拒否する。"""
    import socket

    monkeypatch.setattr(
        socket,
        "create_connection",
        lambda *a, **kw: (_ for _ in ()).throw(AssertionError("unexpected network socket")),
    )
    expected = core.i18n.t("u9.url_userinfo_not_allowed")
    for call in (
        lambda: core._base_url_for_provider("OpenAI", bad_url),
        lambda: core.list_models("OpenAI", bad_url, timeout=2, api_key="sk-FAKE-OK"),
    ):
        with pytest.raises(ValueError) as exc_info:
            call()
        assert str(exc_info.value) == expected
        assert "FAKE-ENC-PW" not in str(exc_info.value)


def test_base_url_keeps_ordinary_urls():
    """停止2の陰性対照: 普通の接続先はそのまま通り、通信層のホストにも '@' が現れない。"""
    import urllib.request

    for provider, url, expected in (
        ("Ollama", "http://localhost:11434", "http://localhost:11434"),
        ("Ollama", "localhost:11434/v1", "http://localhost:11434"),
        ("OpenAI", "https://api.openai.com/v1", "https://api.openai.com/v1"),
        ("OpenAI", "http://127.0.0.1:1234/v1", "http://127.0.0.1:1234/v1"),
        ("OpenAI", "http://[::1]:1234/v1", "http://[::1]:1234/v1"),
        ("OpenAI", "https://api.example.invalid/v1/a%40b%3Ac", "https://api.example.invalid/v1/a%40b%3Ac"),
    ):
        base = core._base_url_for_provider(provider, url)
        assert base == expected
        assert "@" not in urllib.request.Request(base).host


def test_url_userinfo_message_explains_basic_auth_is_unsupported():
    message = core.i18n.t_lang("japanese", "u9.url_userinfo_not_allowed")
    assert "API キー欄" in message
    assert "Basic 認証" in message and "対応していません" in message


@pytest.mark.parametrize(
    "harmless",
    [
        "authorization の設定を確認してください",
        "Authorization ヘッダーの説明: 値は API キー欄から作られます",
        "Authorization: 設定画面を確認してください",
        "API_KEY: 未設定です",
        "the authorization: header was rejected by the server",
        "see api-key: settings screen",
        "C:/Mods/authorization=mod/localization/english/events_l_english.yml",
        "/Users/someone/Mods/api_key=notes/readme.txt",
        ' k1:0 "The authorization: sealed by the king"',
        "x-api-key:\nnext line stays",
        "x-goog-api-key=\nnext line stays",
        "Authorization:\n翻訳文 k1 Hello",
        "api_key=\nnext line stays",
        "'Authorization': \n'next line stays'",
        "nonnumeric port:\nfoo@bar",
    ],
)
def test_redaction_keeps_harmless_text_and_stays_within_line(harmless):
    """伏せ字の過剰: 説明文・Mod パス・翻訳文・値が空のヘッダー行の次行は変えない。"""
    assert core.redact_sensitive_text(harmless) == harmless


@pytest.mark.parametrize(
    "text, expected",
    [
        ("Authorization: Bearer sk-FAKE-R1", "Authorization: [REDACTED]"),
        ("detail Authorization: Bearer sk-FAKE-R2 tail", "detail Authorization: [REDACTED] tail"),
        ("detail Authorization: Basic FAKEBASIC0123 tail", "detail Authorization: [REDACTED] tail"),
        ("Authorization: sk-FAKE-R3", "Authorization: [REDACTED]"),
        ("  api_key: sk-FAKE-R4", "  api_key: [REDACTED]"),
        ("Error (api_key=sk-FAKE-R5)", "Error (api_key=[REDACTED])"),
        ("GET /v1?api_key=sk-FAKE-R6", "GET /v1?api_key=[REDACTED]"),
        ("{'Authorization': 'Bearer sk-FAKE-R7'}", "{'Authorization': '[REDACTED]'}"),
        ('{"api-key": "sk-FAKE-R8"}', '{"api-key": "[REDACTED]"}'),
        ("{'Proxy-Authorization': sk-FAKE-R9}", "{'Proxy-Authorization': [REDACTED]}"),
        ("sent x-api-key: sk-FAKE-R10 ok", "sent x-api-key: [REDACTED] ok"),
        ("sent x-goog-api-key=sk-FAKE-R11 ok", "sent x-goog-api-key=[REDACTED] ok"),
        ("Invalid header value b'Bearer sk-FAKE-R12\\nT'", "Invalid header value [REDACTED]"),
        ("https://alice:FAKE-R13@api.example.invalid/v1", "https://[REDACTED]@api.example.invalid/v1"),
        ("nonnumeric port: 'FAKE-R14@host'", "nonnumeric port: '[REDACTED]@host'"),
        ("x-api-key:\nx-api-key: sk-FAKE-R15", "x-api-key:\nx-api-key: [REDACTED]"),
    ],
)
def test_redaction_still_hides_header_shaped_secrets(text, expected):
    """伏せ字の過剰の対照: ヘッダーの形・Bearer・URL userinfo・nonnumeric port は従来どおり伏せる。"""
    assert core.redact_sensitive_text(text) == expected


@pytest.mark.parametrize(
    "text",
    [
        "Authorization: Bearer sk-FAKE-I1",
        "detail Authorization: Basic FAKEBASIC0123 tail",
        "x-api-key: Bearer sk-FAKE-I2",
        "Invalid header value b'Bearer sk-FAKE-I3\\nT' / api_key=sk-FAKE-I4",
        "{'Authorization': 'Bearer sk-FAKE-I5'}",
        "ERROR Authorization: Bearer [REDACTED]",
        "Authorization: Bearer [REDACTED]",
        "x-api-key: Bearer [REDACTED]",
        "ERROR api_key=Bearer [REDACTED]",
    ],
)
def test_redaction_is_idempotent(text):
    """record_error で伏せたログを診断 ZIP でもう一度伏せても、伏せ字が崩れない。"""
    once = core.redact_sensitive_text(text)
    assert "sk-FAKE" not in once and "FAKEBASIC" not in once
    assert "[REDACTED]]" not in once
    assert core.redact_sensitive_text(once) == once


@pytest.mark.parametrize(
    "text, expected",
    [
        ("ERROR Authorization: sk-FAKE-0123456789abcdef tail", "ERROR Authorization: [REDACTED] tail"),
        ("2026-11-30 20:30:00 api_key: sk-FAKE-0123456789abcdef", "2026-11-30 20:30:00 api_key: [REDACTED]"),
        ("detail: api-key = FAKEAIza0123456789_abcdefg", "detail: api-key = [REDACTED]"),
        # 陰性対照：行の途中でも、短い語や記号・数字の無い語は鍵らしくないので変えない
        ("the authorization: header was rejected", "the authorization: header was rejected"),
        ("the authorization: internationalization", "the authorization: internationalization"),
        ("see api-key: settings screen", "see api-key: settings screen"),
    ],
)
def test_redaction_hides_token_like_values_after_general_names_mid_line(text, expected):
    """行の途中の `Name: value` でも、値が鍵らしい形（16 字以上で数字・-・_ を含む）なら伏せる。"""
    assert core.redact_sensitive_text(text) == expected


_LEGACY_HEADER_VALUE_LINES = (
    # 旧版が書いた http.client の例外文。ヘッダー名が無く、値（repr）だけを含む。
    "ValueError: Invalid header value b'Bearer sk-FAKE-HV-OPENAI\\nX'",
    "ValueError: Invalid header value b'sk-ant-FAKE-HV-ANTH\\nX'",
    "ValueError: Invalid header value b'FAKE-HV-GEMINI-AIza\\rX'",
    'ValueError: Invalid header value b"sk-ant-FAKE-HV-DQ\'q\\r\\nX"',
    "ValueError: Invalid header value 'sk-ant-FAKE-HV-STR\\nX'",
    '{"message": "Invalid header value b\'sk-ant-FAKE-HV-JSON\\\\nX\'", "file": "a.yml"}',
    "ValueError: Invalid header value b'sk-ant-FAKE-HV-CUT",
    "InvalidURL: URL can't contain control characters. '/v1/FAKE-HV-URL\\n' (found at least '\\n')",
    "ValueError: Tunnel host can't contain control characters 'FAKE-HV-TUNNEL\\n'",
)
_LEGACY_HEADER_VALUE_FAKES = (
    "FAKE-HV-OPENAI", "FAKE-HV-ANTH", "FAKE-HV-GEMINI", "FAKE-HV-DQ", "FAKE-HV-STR", "FAKE-HV-JSON",
    "FAKE-HV-CUT", "FAKE-HV-URL", "FAKE-HV-TUNNEL",
)


@pytest.mark.parametrize("line", _LEGACY_HEADER_VALUE_LINES)
def test_redaction_hides_whole_value_after_http_client_exception_labels(line):
    """http.client の値入り例外ラベルに続く値は、Bearer やヘッダー名が無くても全体を伏せ、再適用でも変わらない。"""
    once = core.redact_sensitive_text(line)
    assert "FAKE-HV" not in once
    assert "[REDACTED]" in once
    assert core.redact_sensitive_text(once) == once


def test_redaction_of_exception_value_keeps_rest_of_line():
    assert (
        core.redact_sensitive_text("a / Invalid header value b'sk-ant-FAKE-HV-ANTH\\nX' / tail 'kept'\nnext 'line'")
        == "a / Invalid header value [REDACTED] / tail 'kept'\nnext 'line'"
    )
    assert (
        core.redact_sensitive_text('{"message": "Invalid header value b\'sk-ant-FAKE-HV-JSON\\\\nX\'", "file": "a.yml"}')
        == '{"message": "Invalid header value [REDACTED]", "file": "a.yml"}'
    )


@pytest.mark.parametrize(
    "harmless",
    [
        "Invalid header value が出たときは API キー欄を確認してください",
        "Invalid header value was reported by the server",
        "Invalid header value:\n'next line stays'",
        "Invalid header name b'x-api-key'",
        "the header value b'plain' is fine",
        ' k1:0 "An invalid header value \'sealed\' by the king"',
        "URL can't contain control characters, so check the endpoint",
    ],
)
def test_redaction_of_exception_value_keeps_harmless_text(harmless):
    """陰性対照: ラベルの直後に引用された値が無い文、別のラベル、次の行は変えない。"""
    assert core.redact_sensitive_text(harmless) == harmless


def test_legacy_header_value_exceptions_hidden_in_zip_and_report_resave(tmp_path, monkeypatch):
    """旧版が書いた値だけの例外文（Bearer 無しを含む）が、既存ログの ZIP 同梱と既存 report の再保存で残らない。"""
    paths = _isolate_log_paths(tmp_path, monkeypatch)
    legacy_log = paths["error_root"] / "errors_20261129.log"
    legacy_original = "old line ok\n" + "\n".join(_LEGACY_HEADER_VALUE_LINES) + "\nlast line ok\n"
    legacy_log.write_text(legacy_original, encoding="utf-8")

    diag_zip = _collect_diag_zip(paths, monkeypatch)
    with zipfile.ZipFile(diag_zip, "r") as zf:
        members = {name: zf.read(name).decode("utf-8") for name in zf.namelist()}
    for name, content in members.items():
        assert "FAKE-HV" not in content, name
    zipped = members["logs/エラー/errors_20261129.log"]
    assert zipped.startswith("old line ok\n") and zipped.endswith("\nlast line ok\n")
    assert zipped.count("\n") == legacy_original.count("\n")
    assert legacy_log.read_text(encoding="utf-8") == legacy_original

    src_dir = tmp_path / "ModHV" / "localization" / "english"
    out_dir = tmp_path / "out_hv"
    src_dir.mkdir(parents=True, exist_ok=True)
    out_dir.mkdir(parents=True, exist_ok=True)
    (src_dir / "events_l_english.yml").write_text('l_english:\n k1:0 "Hello"\n', encoding="utf-8-sig")
    legacy_errors = [
        {"file": "events_l_english.yml", "error_type": "ValueError", "message": line.split(": ", 1)[1]}
        for line in _LEGACY_HEADER_VALUE_LINES[:5]
    ]
    legacy_report = out_dir / "translation_error_report.json"
    core.save_json(
        legacy_report,
        {
            "generated_at": "2026-11-29T10:00:00+0900",
            "input": str(tmp_path / "ModHV"),
            "output": str(out_dir),
            "interrupted": False,
            "encoding_recoveries": [],
            "file_errors": legacy_errors,
            "llm_failures": [{"file": "events_l_english.yml", "key": "k1", "reason": legacy_errors[1]["message"]}],
            "attempts": [{"generated_at": "2026-11-28T10:00:00+0900", "file_errors": legacy_errors, "llm_failures": []}],
        },
    )
    assert "FAKE-HV-ANTH" in legacy_report.read_text(encoding="utf-8")
    monkeypatch.setattr(core, "translate_batch", lambda _u, _m, jobs, *_a, **_kw: ["こんにちは" for _ in jobs])
    result = core.run_translation(
        tmp_path / "ModHV",
        out_dir,
        "https://api.example.invalid/v1",
        "model-x",
        "japanese",
        workers=1,
        batch_size=5,
        auto_qa=False,
        provider="OpenAI",
        api_key="sk-FAKE-OK",
        cache_path=tmp_path / "cache_hv.json",
    )
    assert Path(result["error_report"]) == legacy_report
    saved_text = legacy_report.read_text(encoding="utf-8")
    assert "FAKE-HV" not in saved_text
    saved = json.loads(saved_text)
    assert len(saved["attempts"]) == 2
    assert saved["attempts"][0]["file_errors"][1]["message"] == "Invalid header value [REDACTED]"
    assert saved["attempts"][0]["file_errors"][0]["file"] == "events_l_english.yml"


_HV_KEYS = {
    "plain": b"sk-ant-FAKE-HV2-A\nX",
    "single": b"sk-ant-FAKE-HV2-A'FAKE-HV2-B\nX",
    "double": b'sk-ant-FAKE-HV2-A"FAKE-HV2-B\rX',
    "both": b"sk-ant-FAKE-HV2-A'FAKE-HV2-B\"FAKE-HV2-C\nX",
    "backslash_end": b"sk-ant-FAKE-HV2-A\nFAKE-HV2-B\\",
    "backslash_quote": b"sk-ant-FAKE-HV2-A\\'FAKE-HV2-B\\\"FAKE-HV2-C\n",
}
_HV_WRAPS = {
    "raw": lambda msg: msg,
    "json": lambda msg: json.dumps({"message": msg, "file": "a.yml"}, ensure_ascii=False),
    "json_in_json": lambda msg: json.dumps({"line": json.dumps({"message": msg})}, ensure_ascii=False),
    "py_repr": lambda msg: repr({"message": msg}),
    "repr_in_json": lambda msg: json.dumps({"detail": repr(ValueError(msg))}, ensure_ascii=False),
}


@pytest.mark.parametrize("wrap", sorted(_HV_WRAPS))
@pytest.mark.parametrize("key", sorted(_HV_KEYS))
@pytest.mark.parametrize("as_bytes", [True, False])
def test_exception_value_hidden_at_any_quoting_depth(key, wrap, as_bytes):
    """値にエスケープされた引用符があっても、構造化ログのどの入れ子でも偽キーの断片が残らない。"""
    value = _HV_KEYS[key] if as_bytes else _HV_KEYS[key].decode("ascii")
    line = _HV_WRAPS[wrap]("Invalid header value %r" % (value,))
    assert "FAKE-HV2" in line
    once = core.redact_sensitive_text(line)
    assert "FAKE-HV2" not in once
    assert "Invalid header value [REDACTED]" in once
    assert core.redact_sensitive_text(once) == once


@pytest.mark.parametrize(
    "text, expected",
    [
        # 境界がはっきりしている形は、同じ行の後続を残す（過剰に消さない対照）
        ("Invalid header value b'sk-FAKE-HV2-A\\nX' / tail 'kept'", "Invalid header value [REDACTED] / tail 'kept'"),
        (
            '{"message": "Invalid header value b\'sk-FAKE-HV2-A\\\\nX\'", "file": "a.yml"}',
            '{"message": "Invalid header value [REDACTED]", "file": "a.yml"}',
        ),
        (
            '{"message": "Invalid header value b\\"sk-FAKE-HV2-A\'q\\\\nX\\"", "file": "a.yml"}',
            '{"message": "Invalid header value [REDACTED]", "file": "a.yml"}',
        ),
        (
            "Invalid header value b'sk-FAKE-HV2-A\\nX' / Invalid header value b'sk-FAKE-HV2-B\\nX' end",
            "Invalid header value [REDACTED] / Invalid header value [REDACTED] end",
        ),
        # 境界が判断できない形（引用符の前の \ の数が開きと違う）は、論理行末まで伏せる
        ("Invalid header value b'sk-FAKE-HV2-A\\'FAKE-HV2-B' tail\nnext 'line'", "Invalid header value [REDACTED]\nnext 'line'"),
        (
            '{"message": "Invalid header value b\\"sk-FAKE-HV2-A\\\\\\"FAKE-HV2-B\\"", "file": "a.yml"}\r\nnext',
            '{"message": "Invalid header value [REDACTED]\r\nnext',
        ),
        # 論理行末は \r\n・\r・\n のどれでも同じ（閉じ引用符あり・なし）
        ("Invalid header value b'sk-FAKE-HV2-A\\nX'\r\nnext 'line'\r\n", "Invalid header value [REDACTED]\r\nnext 'line'\r\n"),
        ("Invalid header value b'sk-FAKE-HV2-A\\nX'\rnext 'line'\r", "Invalid header value [REDACTED]\rnext 'line'\r"),
        ("Invalid header value b'sk-FAKE-HV2-A\r\nnext 'line'\r\n", "Invalid header value [REDACTED]\r\nnext 'line'\r\n"),
        ("Invalid header value b'sk-FAKE-HV2-A\rnext 'line'\r", "Invalid header value [REDACTED]\rnext 'line'\r"),
        ("Invalid header value b'sk-FAKE-HV2-A\nnext 'line'\n", "Invalid header value [REDACTED]\nnext 'line'\n"),
        ("Invalid header value b'sk-FAKE-HV2-A\r", "Invalid header value [REDACTED]\r"),
        ("Invalid header value 'sk-FAKE-HV2-A", "Invalid header value [REDACTED]"),
        # 陰性対照：引用された値が続かない文と次の行は変えない
        ("Invalid header value was reported\r\n'next line stays'\r\n", "Invalid header value was reported\r\n'next line stays'\r\n"),
        ("Invalid header value\r'next line stays'", "Invalid header value\r'next line stays'"),
        ("翻訳文 k1 'Hello'\r\nMod: C:\\Mods\\it's\\loc\r\n", "翻訳文 k1 'Hello'\r\nMod: C:\\Mods\\it's\\loc\r\n"),
    ],
)
def test_exception_value_boundaries_and_logical_line_ends(text, expected):
    assert core.redact_sensitive_text(text) == expected


@pytest.mark.parametrize("eol", ["\r\n", "\r", "\n"])
def test_legacy_exception_values_hidden_in_zip_and_report_for_any_line_ending(tmp_path, monkeypatch, eol):
    """CRLF・CR だけの旧ログ（閉じ引用符あり・なし、エスケープ引用入り）でも ZIP 同梱と report 再保存で偽キーが残らない。"""
    paths = _isolate_log_paths(tmp_path, monkeypatch)
    both = "Invalid header value %r" % (_HV_KEYS["both"],)
    lines = [
        "old line 'ok'",
        "ValueError: Invalid header value b'sk-ant-FAKE-HV2-CLOSED\\nX'",
        "after closed 'stays'",
        "ValueError: Invalid header value b'sk-ant-FAKE-HV2-OPEN",
        "after open 'stays'",
        "ValueError: " + both,
        json.dumps({"message": both, "file": "a.yml"}, ensure_ascii=False),
        "last line 'ok'",
    ]
    legacy_log = paths["error_root"] / "errors_20261129.log"
    legacy_bytes = (eol.join(lines) + eol).encode("utf-8")
    legacy_log.write_bytes(legacy_bytes)

    diag_zip = _collect_diag_zip(paths, monkeypatch)
    with zipfile.ZipFile(diag_zip, "r") as zf:
        members = {name: zf.read(name).decode("utf-8") for name in zf.namelist()}
    for name, content in members.items():
        assert "FAKE-HV2" not in content, name
    zipped = members["logs/エラー/errors_20261129.log"].split(eol)
    assert len(zipped) == len(lines) + 1
    assert zipped[0] == lines[0] and zipped[2] == lines[2] and zipped[4] == lines[4] and zipped[7] == lines[7]
    assert zipped[1] == "ValueError: Invalid header value [REDACTED]"
    assert zipped[3] == "ValueError: Invalid header value [REDACTED]"
    assert legacy_log.read_bytes() == legacy_bytes

    src_dir = tmp_path / "ModHV2" / "localization" / "english"
    out_dir = tmp_path / "out_hv2"
    src_dir.mkdir(parents=True, exist_ok=True)
    out_dir.mkdir(parents=True, exist_ok=True)
    (src_dir / "events_l_english.yml").write_text('l_english:\n k1:0 "Hello"\n', encoding="utf-8-sig")
    messages = [
        both,
        f"Invalid header value b'sk-ant-FAKE-HV2-OPEN{eol}next 'stays'",
        f"Invalid header value b'sk-ant-FAKE-HV2-CLOSED\\nX'{eol}next 'stays'",
        json.dumps({"message": both}),
    ]
    legacy_errors = [{"file": "events_l_english.yml", "error_type": "ValueError", "message": m} for m in messages]
    legacy_report = out_dir / "translation_error_report.json"
    core.save_json(
        legacy_report,
        {
            "generated_at": "2026-11-29T10:00:00+0900",
            "input": str(tmp_path / "ModHV2"),
            "output": str(out_dir),
            "interrupted": False,
            "encoding_recoveries": [],
            "file_errors": legacy_errors,
            "llm_failures": [],
            "attempts": [{"generated_at": "2026-11-28T10:00:00+0900", "file_errors": legacy_errors, "llm_failures": []}],
        },
    )
    assert "FAKE-HV2" in legacy_report.read_text(encoding="utf-8")
    monkeypatch.setattr(core, "translate_batch", lambda _u, _m, jobs, *_a, **_kw: ["こんにちは" for _ in jobs])
    result = core.run_translation(
        tmp_path / "ModHV2",
        out_dir,
        "https://api.example.invalid/v1",
        "model-x",
        "japanese",
        workers=1,
        batch_size=5,
        auto_qa=False,
        provider="OpenAI",
        api_key="sk-FAKE-OK",
        cache_path=tmp_path / "cache_hv2.json",
    )
    assert Path(result["error_report"]) == legacy_report
    saved_text = legacy_report.read_text(encoding="utf-8")
    assert "FAKE-HV2" not in saved_text
    saved = json.loads(saved_text)["attempts"][0]["file_errors"]
    assert saved[0]["message"] == "Invalid header value [REDACTED]"
    assert saved[1]["message"] == f"Invalid header value [REDACTED]{eol}next 'stays'"
    assert saved[2]["message"] == f"Invalid header value [REDACTED]{eol}next 'stays'"


def _many_labels_line(count: int) -> str:
    return " / ".join(f"Invalid header value b'sk-ant-FAKE-RC-{i}\\nX'" for i in range(count))


def test_many_exception_labels_on_one_line_do_not_depend_on_recursion_depth():
    """同じ行に例外ラベルが再帰上限を超えて並んでも、伏せが短時間で完了し偽キーが残らない。"""
    import time

    count = sys.getrecursionlimit() * 5
    line = "head 'kept' / " + _many_labels_line(count) + " / tail 'kept'"
    # 行末の探索を毎回やり直さないこと（長い行でも二乗時間にならない）の確認用に、長い尾を付ける
    line += " " + "x" * 2_000_000 + "\nnext 'line'\n"
    start = time.perf_counter()
    out = core.redact_sensitive_text(line)
    elapsed = time.perf_counter() - start
    assert "FAKE-RC" not in out
    assert out.count("Invalid header value [REDACTED]") == count
    assert out.startswith("head 'kept' / Invalid header value [REDACTED] / Invalid")
    assert out.endswith("x\nnext 'line'\n") and " / tail 'kept' x" in out
    assert elapsed < 5.0
    # 陰性対照：少数のラベルでも同じ結果の形になる
    assert core.redact_sensitive_text(_many_labels_line(3)) == " / ".join(["Invalid header value [REDACTED]"] * 3)
    # 境界不明の値の後ろは、同じ行に後続ラベルがあっても論理行末まで伏せる（従来どおり）
    assert (
        core.redact_sensitive_text("Invalid header value b'sk-FAKE-RC-A\\'q' / " + _many_labels_line(2) + "\nnext")
        == "Invalid header value [REDACTED]\nnext"
    )


def _write_legacy_report(tmp_path: Path, mod: str, out: str, messages: list) -> tuple:
    src_dir = tmp_path / mod / "localization" / "english"
    out_dir = tmp_path / out
    src_dir.mkdir(parents=True, exist_ok=True)
    out_dir.mkdir(parents=True, exist_ok=True)
    (src_dir / "events_l_english.yml").write_text('l_english:\n k1:0 "Hello"\n', encoding="utf-8-sig")
    legacy_errors = [{"file": "events_l_english.yml", "error_type": "ValueError", "message": m} for m in messages]
    legacy_report = out_dir / "translation_error_report.json"
    core.save_json(
        legacy_report,
        {
            "generated_at": "2026-11-29T10:00:00+0900",
            "input": str(tmp_path / mod),
            "output": str(out_dir),
            "interrupted": False,
            "encoding_recoveries": [],
            "file_errors": legacy_errors,
            "llm_failures": [],
            "attempts": [{"generated_at": "2026-11-28T10:00:00+0900", "file_errors": legacy_errors, "llm_failures": []}],
        },
    )
    return tmp_path / mod, out_dir, legacy_report


def _resave_report(tmp_path: Path, monkeypatch, mod_dir: Path, out_dir: Path, tag: str) -> Path:
    monkeypatch.setattr(core, "translate_batch", lambda _u, _m, jobs, *_a, **_kw: ["こんにちは" for _ in jobs])
    result = core.run_translation(
        mod_dir,
        out_dir,
        "https://api.example.invalid/v1",
        "model-x",
        "japanese",
        workers=1,
        batch_size=5,
        auto_qa=False,
        provider="OpenAI",
        api_key="sk-FAKE-OK",
        cache_path=tmp_path / f"cache_{tag}.json",
    )
    return Path(result["error_report"])


def test_many_exception_labels_in_zip_and_report_resave(tmp_path, monkeypatch):
    """実経路: ラベルが数千個並ぶ単一行の旧ログ・旧 report でも、ZIP 生成と再保存が完了し偽キーが残らない。"""
    paths = _isolate_log_paths(tmp_path, monkeypatch)
    count = sys.getrecursionlimit() * 3
    line = _many_labels_line(count)
    (paths["error_root"] / "errors_20261129.log").write_text("old line ok\n" + line + "\nlast line ok\n", encoding="utf-8")

    diag_zip = _collect_diag_zip(paths, monkeypatch)
    with zipfile.ZipFile(diag_zip, "r") as zf:
        members = {name: zf.read(name).decode("utf-8") for name in zf.namelist()}
    for name, content in members.items():
        assert "FAKE-RC" not in content, name
    zipped = members["logs/エラー/errors_20261129.log"]
    assert zipped.startswith("old line ok\n") and zipped.endswith("\nlast line ok\n")
    assert zipped.count("Invalid header value [REDACTED]") == count
    assert json.loads(members["diagnostics.json"])["skipped_logs"] == []

    mod_dir, out_dir, legacy_report = _write_legacy_report(tmp_path, "ModRC", "out_rc", [line, "plain message"])
    assert _resave_report(tmp_path, monkeypatch, mod_dir, out_dir, "rc") == legacy_report
    saved_text = legacy_report.read_text(encoding="utf-8")
    assert "FAKE-RC" not in saved_text
    saved = json.loads(saved_text)["attempts"][0]["file_errors"]
    assert saved[0]["message"].count("Invalid header value [REDACTED]") == count
    assert saved[1]["message"] == "plain message"


def test_redaction_failure_skips_log_and_replaces_report_value(tmp_path, monkeypatch):
    """防御の重ね: 伏せ処理が例外を投げても、ZIP は当該ログを中身なしで見送って完了し、report は固定の伏せ字で保存を完了する。"""
    paths = _isolate_log_paths(tmp_path, monkeypatch)
    real_redact = core.redact_sensitive_text

    def flaky_redact(text):
        if isinstance(text, str) and "FAKE-BOOM" in text:
            raise RecursionError("maximum recursion depth exceeded")
        return real_redact(text)

    monkeypatch.setattr(core, "redact_sensitive_text", flaky_redact)

    (paths["error_root"] / "boom.log").write_text("x-api-key: sk-FAKE-BOOM-LOG\n", encoding="utf-8")
    # 陰性対照：伏せが成功するログは従来どおり入る
    (paths["error_root"] / "fine.log").write_text("fine line ok\nx-api-key: sk-FAKE-FINE\n", encoding="utf-8")

    diag_zip = _collect_diag_zip(paths, monkeypatch)
    with zipfile.ZipFile(diag_zip, "r") as zf:
        members = {name: zf.read(name).decode("utf-8") for name in zf.namelist()}
    for name, content in members.items():
        assert "FAKE-BOOM" not in content and "FAKE-FINE" not in content, name
    assert "logs/エラー/boom.log" not in members
    assert members["logs/エラー/fine.log"] == "fine line ok\nx-api-key: [REDACTED]\n"
    assert json.loads(members["diagnostics.json"])["skipped_logs"] == [
        {"path": "logs/エラー/boom.log", "reason": "redaction_failed"}
    ]

    mod_dir, out_dir, legacy_report = _write_legacy_report(
        tmp_path, "ModBoom", "out_boom", ["x-api-key: sk-FAKE-BOOM-REPORT", "x-api-key: sk-FAKE-FINE-REPORT", "plain message"]
    )
    assert _resave_report(tmp_path, monkeypatch, mod_dir, out_dir, "boom") == legacy_report
    saved_text = legacy_report.read_text(encoding="utf-8")
    assert "FAKE-BOOM" not in saved_text and "FAKE-FINE" not in saved_text
    saved_obj = json.loads(saved_text)
    assert len(saved_obj["attempts"]) == 2
    saved = saved_obj["attempts"][0]["file_errors"]
    assert saved[0] == {"file": "events_l_english.yml", "error_type": "ValueError", "message": "[REDACTED]"}
    assert saved[1]["message"] == "x-api-key: [REDACTED]"
    assert saved[2]["message"] == "plain message"


@pytest.mark.parametrize(
    "unit",
    ["x", "x-", "a.b", "%40", "~u", "a:", "a@", "a/", "'", "\\", "Bearer ", "api_key=", "authorization: ", "a://"],
)
def test_redaction_time_stays_linear_on_long_unbroken_lines(unit):
    """区切りの無い長い行（上限 5 MB のログにあり得る）でも、伏せが位置ごとの読み直しで止まらない。"""
    import time

    text = unit * (200_000 // len(unit))
    start = time.perf_counter()
    core.redact_sensitive_text(text)
    assert time.perf_counter() - start < 2.0


@pytest.mark.parametrize(
    "text, expected",
    [
        # 陰性対照：長さの上限を置いても、普通の長さの方式名・利用者名は従来どおり伏せる
        ("see user%40name:FAKE-LB-PW@host:8080/v1 ok", "see [REDACTED]@host:8080/v1 ok"),
        ("/~user:FAKE-LB-PW@host:8080", "/~[REDACTED]@host:8080"),
        ("1https://alice:FAKE-LB-PW@api.example.invalid/v1", "1https://[REDACTED]@api.example.invalid/v1"),
        ("x" * 100 + "https://alice:FAKE-LB-PW@api.example.invalid/v1", "x" * 100 + "https://[REDACTED]@api.example.invalid/v1"),
        ("u" * 200 + ":FAKE-LB-PW@host:8080", "[REDACTED]@host:8080"),
    ],
)
def test_bounded_userinfo_patterns_still_redact(text, expected):
    assert core.redact_sensitive_text(text) == expected


@pytest.mark.parametrize("length", [257, 1000, 100_000])
def test_long_schemeless_user_name_is_still_redacted(length):
    """方式なし URL の利用者名が長くても（257 字以上）、認証部は伏せる。"""
    text = "see " + "u" * length + ":FAKE-LONG-PW@host:8080/v1 ok\nnext 'line'"
    assert core.redact_sensitive_text(text) == "see [REDACTED]@host:8080/v1 ok\nnext 'line'"
    text = "see /~" + "u%40" * (length // 4 + 1) + ":FAKE-LONG-PW@host/v1 ok"
    assert core.redact_sensitive_text(text) == "see /~[REDACTED]@host/v1 ok"


@pytest.mark.parametrize("length", [32, 33, 1000, 100_000])
def test_long_url_scheme_is_still_redacted(length):
    """方式名が長くても（32 字以上）、方式付き URL の認証部は伏せる。"""
    scheme = "s" * (length - 6) + "+a.b-c"
    text = f"see {scheme}://alice:FAKE-LONG-PW@api.example.invalid/v1 ok\nnext 'line'"
    assert core.redact_sensitive_text(text) == f"see {scheme}://[REDACTED]@api.example.invalid/v1 ok\nnext 'line'"
    text = "1" * length + "x://alice:FAKE-LONG-PW@h/v1"
    assert core.redact_sensitive_text(text) == "1" * length + "x://[REDACTED]@h/v1"


@pytest.mark.parametrize(
    "unit",
    ["a@", "a:b@", "u:p@h:1/ ", "u:p@h ", "a://b@", "a://", "1://u@", "%40:", "~u:", "u:p@h/x@y/", "@", ":@", "a:@", "x"],
)
def test_userinfo_scan_time_stays_linear_with_many_at_signs(unit):
    """'@' や ':'・'://' が大量に並ぶ 2 MB の行でも、伏せが短時間で終わる（閾値は重い機械向けに余裕を持たせる）。"""
    import time

    text = unit * (2_000_000 // len(unit))
    start = time.perf_counter()
    out = core.redact_sensitive_text(text)
    assert time.perf_counter() - start < 30.0
    if unit == "u:p@h:1/ ":
        assert out == "[REDACTED]@h:1/ " * (2_000_000 // len(unit))
    elif unit == "a://b@":
        assert out == "a://[REDACTED]@" * (2_000_000 // len(unit))
    elif unit in ("a@", "u:p@h ", "@", "x"):
        # 陰性対照：ポートもパスも無い `u:p@h`、メールアドレス風の並びは変えない
        assert out == text


_ORIGINAL_URL_USERINFO_RE = __import__("re").compile(r"""(?i)([a-z][a-z0-9+.-]*://)([^\s/@'"<>]+@)""")
_ORIGINAL_SCHEMELESS_USERINFO_RE = __import__("re").compile(
    r"""(?<![\w.:/-])([A-Za-z0-9._~%-]+):([^\s/@'"<>]+)@([A-Za-z0-9._-]+(?::\d+(?:/[^\s'"<>]*)?|/[^\s'"<>]*))"""
)


def _original_userinfo_redaction(text: str) -> str:
    out = _ORIGINAL_URL_USERINFO_RE.sub(r"\1[REDACTED]@", text)
    return _ORIGINAL_SCHEMELESS_USERINFO_RE.sub(r"[REDACTED]@\3", out)


def test_userinfo_scan_matches_original_unbounded_patterns():
    """陰性対照を兼ねる: 長さ上限の無い元の正規表現（7700825 の形）と、短い入力 4 万件で結果が一致する。

    伏せるもの（user:pass@host:port、scheme://user@）も、変えないもの（メールアドレス風、普通の文、次の行）も同じ。
    """
    import random

    rng = random.Random(960)
    # 1 文字ずつの乱数では一致する形がほとんど出ないので、認証部を作りやすい断片をつないで作る
    tokens = ["u", "Z9", "p", "h", ":", ":", "@", "@", "://", "/", ":80", " ", "\n", "\t", "~", "%40", ".", "-", "+",
              "_", "1", "é", "'", '"', "<", ">", "!", "=", ",", "x.y", "a:b@", "s://"]
    fixed = [
        "mail me: a:b@host/path",
        "contact someone@example.com please",
        "user@host:22 ok",
        "a:b@c",
        "https://alice:pw@api.example.invalid/v1\nnext line a:b",
        "//~u:p@h:1/x@y:2/ z:w@q/",
        "a://b://c@d e:f@g:1",
        "é:p@h/ x!u:p@h:80 1+x://u@h",
        "u:p@h:80u2:p2@h2/ a://x@b://y@",
        "see 'u:p@h/' and <u:p@h:1>",
    ]
    samples = fixed + ["".join(rng.choices(tokens, k=rng.randint(1, 12))) for _ in range(40_000)]
    changed = 0
    for sample in samples:
        expected = _original_userinfo_redaction(sample)
        assert core._redact_userinfo(sample) == expected, repr(sample)
        changed += expected != sample
    # 試験が空振りでないこと（伏せる例も変えない例も十分に含む）
    assert 500 < changed < len(samples) - 500


def test_checkpoint_file_error_redacts_secrets_and_keeps_plain_error(tmp_path, monkeypatch):
    """Fable 監査6 (a)(c): checkpoint の例外文が保存前に伏せられ、秘密でない例外文は読める形で残る。"""
    import socket

    _isolate_log_paths(tmp_path, monkeypatch)
    monkeypatch.setattr(
        socket,
        "create_connection",
        lambda *a, **kw: (_ for _ in ()).throw(AssertionError("unexpected network socket")),
    )

    mod_dir = tmp_path / "ModCheckpoint" / "localization" / "english"
    out_dir = tmp_path / "out_checkpoint"
    mod_dir.mkdir(parents=True, exist_ok=True)
    file_secret = mod_dir / "01_secret_l_english.yml"
    file_plain = mod_dir / "02_plain_l_english.yml"
    file_secret.write_text('l_english:\n k1:0 "Hello"\n', encoding="utf-8-sig")
    file_plain.write_text('l_english:\n k2:0 "World"\n', encoding="utf-8-sig")

    secret_exc_msg = (
        "Request failed for https://user:pass@api.example.invalid/v1 "
        "with Authorization: Bearer sk-test-DUMMY"
    )
    plain_exc_msg = "HTTP 504 gateway timeout on localization file"

    def _failing_process_file(in_path, *_a, **_kw):
        if Path(in_path).name == file_secret.name:
            raise RuntimeError(secret_exc_msg)
        raise RuntimeError(plain_exc_msg)

    monkeypatch.setattr(core, "process_file", _failing_process_file)

    state = SimpleNamespace(
        workspace_revision=1,
        queue_items=[{"input": str(tmp_path / "ModCheckpoint"), "output": str(out_dir)}],
        current_queue_index=0,
        _settings_dict=lambda: {"provider": "OpenAI", "model": "model-x", "url": "https://api.example.invalid/v1"},
        _write_session_file=lambda **kw: main.App._write_session_file(state, **kw),
    )

    captured_checkpoints = []
    captured_progress = []
    persisted_snapshots = []

    def _on_checkpoint(payload):
        captured_checkpoints.append(dict(payload))
        main.App._checkpoint(state, payload)
        persisted_snapshots.append(
            (
                main.SESSION_PATH.read_text(encoding="utf-8"),
                main.RESUME_STATE_PATH.read_text(encoding="utf-8"),
            )
        )

    controller = core.TranslationController(
        progress_callback=lambda p: captured_progress.append(dict(p)),
        checkpoint_callback=_on_checkpoint,
    )

    core.run_translation(
        tmp_path / "ModCheckpoint",
        out_dir,
        "https://api.example.invalid/v1",
        "model-x",
        "japanese",
        workers=1,
        batch_size=5,
        auto_qa=False,
        provider="OpenAI",
        api_key="sk-test-DUMMY",
        cache_path=tmp_path / "cache.json",
        controller=controller,
    )

    assert len(captured_checkpoints) == 2
    assert len(persisted_snapshots) == 2

    # (a) 文中に Bearer / URL 認証を含む例外: checkpoint・session.json・resume_state.json に生値が残らない
    secret_cp = captured_checkpoints[0]
    secret_session_text, secret_resume_text = persisted_snapshots[0]
    for text in (secret_cp["file_error"], secret_session_text, secret_resume_text):
        assert "sk-test-DUMMY" not in text
        assert "user:pass" not in text
        assert "pass@" not in text
    assert "[REDACTED]" in secret_cp["file_error"]
    assert "api.example.invalid/v1" in secret_cp["file_error"]

    # 画面通知（controller.notify）と同じ伏せ済み文が使われていること
    file_error_events = [p for p in captured_progress if p.get("kind") == "file_error"]
    assert len(file_error_events) == 2
    assert secret_cp["file_error"] == file_error_events[0]["message"]

    # (c) 対照: 秘密でない例外文は読める形で残る
    plain_cp = captured_checkpoints[1]
    plain_session_text, plain_resume_text = persisted_snapshots[1]
    assert plain_cp["file_error"] == plain_exc_msg
    assert json.loads(plain_session_text)["checkpoint"]["file_error"] == plain_exc_msg
    assert json.loads(plain_resume_text)["checkpoint"]["file_error"] == plain_exc_msg


def test_diagnostic_zip_redacts_all_string_values_in_legacy_session_and_resume(tmp_path, monkeypatch):
    """Fable 監査6 (b)(c): 旧形式の session/resume（生値入り）の診断 ZIP で全文字列値を伏せ、非秘密文は残す。"""
    import socket

    paths = _isolate_log_paths(tmp_path, monkeypatch)
    monkeypatch.setattr(
        socket,
        "create_connection",
        lambda *a, **kw: (_ for _ in ()).throw(AssertionError("unexpected network socket")),
    )

    plain_exc_msg = "HTTP 504 gateway timeout on localization file"
    legacy_payload = {
        "schema_version": 1,
        "saved_at_ns": 10_000,
        "settings": {
            "provider": "OpenAI",
            "model": "model-x",
            "url": "https://user:pass@api.example.invalid/v1?key=sk-test-DUMMY&model=x",
        },
        "queue": [
            {
                "input": "ModLegacy",
                "last_error": "Proxy error via user:pass@proxy.example.invalid:8080/v1 with x-api-key: sk-test-DUMMY",
                "plain_error": plain_exc_msg,
            }
        ],
        "checkpoint": {
            "current_file": "events_l_english.yml",
            "file_error": (
                "Request failed for https://user:pass@api.example.invalid/v1 "
                "with Authorization: Bearer sk-test-DUMMY"
            ),
            "plain_error": plain_exc_msg,
        },
        "custom_notes": [
            "ValueError: Invalid header value b'sk-test-DUMMY'",
            "ordinary note without secrets",
        ],
    }
    core.save_json(main.SESSION_PATH, legacy_payload)
    core.save_json(main.RESUME_STATE_PATH, legacy_payload)
    orig_session_text = main.SESSION_PATH.read_text(encoding="utf-8")
    orig_resume_text = main.RESUME_STATE_PATH.read_text(encoding="utf-8")

    diag_zip = _collect_diag_zip(paths, monkeypatch)
    with zipfile.ZipFile(diag_zip, "r") as zf:
        for member in ("session_sanitized.json", "resume_state_sanitized.json"):
            text = zf.read(member).decode("utf-8")
            assert "sk-test-DUMMY" not in text
            assert "user:pass" not in text
            assert "pass@" not in text
            parsed = json.loads(text)
            # 既知欄・未知欄・リスト要素すべて伏せ済み
            assert "[REDACTED]" in parsed["checkpoint"]["file_error"]
            assert "api.example.invalid/v1" in parsed["checkpoint"]["file_error"]
            assert "[REDACTED]" in parsed["queue"][0]["last_error"]
            assert "[REDACTED]" in parsed["custom_notes"][0]
            # 対照: 秘密でない例外文・通常メモは読める形で残る
            assert parsed["checkpoint"]["plain_error"] == plain_exc_msg
            assert parsed["queue"][0]["plain_error"] == plain_exc_msg
            assert parsed["custom_notes"][1] == "ordinary note without secrets"
            assert parsed["settings"]["url"] == "https://api.example.invalid/v1?key=REDACTED&model=x"

    # 元の session.json / resume_state.json は書き換えない
    assert main.SESSION_PATH.read_text(encoding="utf-8") == orig_session_text
    assert main.RESUME_STATE_PATH.read_text(encoding="utf-8") == orig_resume_text


def test_inline_url_query_redacted_across_checkpoint_zip_and_record_error(tmp_path, monkeypatch):
    """監査6 戻し対応: 文中URLのクエリ値は許可リスト(model/api_version)以外を REDACTED にし、checkpoint・診断ZIP・record_error で一貫させる。"""
    import socket

    paths = _isolate_log_paths(tmp_path, monkeypatch)
    monkeypatch.setattr(
        socket,
        "create_connection",
        lambda *a, **kw: (_ for _ in ()).throw(AssertionError("unexpected network socket")),
    )

    plain_msg = "plain text key=keep-me & not a url"
    inline_query_exc = (
        "request failed: https://h/v1?key=sk-test-DUMMY"
        "&model=x&api-version=2024-01-01#access_token=sk-test-DUMMY-FRAG"
    )

    # 1. checkpoint 両ファイル（session.json / resume_state.json）
    mod_dir = tmp_path / "ModInlineQuery" / "localization" / "english"
    out_dir = tmp_path / "out_inline_query"
    mod_dir.mkdir(parents=True, exist_ok=True)
    file_query = mod_dir / "01_query_l_english.yml"
    file_plain = mod_dir / "02_plain_l_english.yml"
    file_query.write_text('l_english:\n k1:0 "Hello"\n', encoding="utf-8-sig")
    file_plain.write_text('l_english:\n k2:0 "World"\n', encoding="utf-8-sig")

    def _failing_process_file(in_path, *_a, **_kw):
        if Path(in_path).name == file_query.name:
            raise RuntimeError(inline_query_exc)
        raise RuntimeError(plain_msg)

    monkeypatch.setattr(core, "process_file", _failing_process_file)

    state = SimpleNamespace(
        workspace_revision=1,
        queue_items=[{"input": str(tmp_path / "ModInlineQuery"), "output": str(out_dir)}],
        current_queue_index=0,
        _settings_dict=lambda: {"provider": "OpenAI", "model": "model-x", "url": "https://api.example.invalid/v1"},
        _write_session_file=lambda **kw: main.App._write_session_file(state, **kw),
    )

    persisted_snapshots = []

    def _on_checkpoint(payload):
        main.App._checkpoint(state, payload)
        persisted_snapshots.append(
            (
                main.SESSION_PATH.read_text(encoding="utf-8"),
                main.RESUME_STATE_PATH.read_text(encoding="utf-8"),
            )
        )

    controller = core.TranslationController(checkpoint_callback=_on_checkpoint)
    core.run_translation(
        tmp_path / "ModInlineQuery",
        out_dir,
        "https://api.example.invalid/v1",
        "model-x",
        "japanese",
        workers=1,
        batch_size=5,
        auto_qa=False,
        provider="OpenAI",
        api_key="sk-test-DUMMY",
        cache_path=tmp_path / "cache.json",
        controller=controller,
    )

    assert len(persisted_snapshots) == 2
    for snap_text in persisted_snapshots[0]:
        assert "sk-test-DUMMY" not in snap_text
        cp_err = json.loads(snap_text)["checkpoint"]["file_error"]
        assert "key=REDACTED" in cp_err
        assert "model=x" in cp_err
        assert "api-version=2024-01-01" in cp_err
        assert "access_token" not in cp_err
    for snap_text in persisted_snapshots[1]:
        assert json.loads(snap_text)["checkpoint"]["file_error"] == plain_msg

    # 2. record_error ログ
    main.record_error(
        "inline query test",
        detail=(
            "request failed (https://h/v1?token=sk-test-DUMMY&api_version=2024-02-01&model=gpt-test)\n"
            + plain_msg
        ),
    )
    err_log = (paths["error_root"] / "errors_20261130.log").read_text(encoding="utf-8")
    assert "sk-test-DUMMY" not in err_log
    assert "token=REDACTED" in err_log
    assert "api_version=2024-02-01" in err_log
    assert "model=gpt-test)" in err_log
    assert plain_msg in err_log

    # 3. 旧形式の session.json / resume_state.json から作った診断 ZIP
    legacy_payload = {
        "schema_version": 1,
        "saved_at_ns": 20_000,
        "checkpoint": {
            "file_error": (
                "request failed: https://h/v1?key=sk-test-DUMMY"
                "&model=x&api_version=2024-02-01"
            ),
            "query_header_error": "request failed: https://h/v1?api-key=sk-test-DUMMY-2&model=x",
            "plain_note": plain_msg,
        },
        "custom_note": "See https://h/v1?model=x authorization: note about auth",
    }
    core.save_json(main.SESSION_PATH, legacy_payload)
    core.save_json(main.RESUME_STATE_PATH, legacy_payload)

    diag_zip = _collect_diag_zip(paths, monkeypatch)
    with zipfile.ZipFile(diag_zip, "r") as zf:
        for member in ("session_sanitized.json", "resume_state_sanitized.json"):
            text = zf.read(member).decode("utf-8")
            assert "sk-test-DUMMY" not in text
            parsed = json.loads(text)
            cp_err = parsed["checkpoint"]["file_error"]
            assert "key=REDACTED" in cp_err
            assert "model=x" in cp_err
            assert "api_version=2024-02-01" in cp_err
            assert "sk-test-DUMMY-2" not in parsed["checkpoint"]["query_header_error"]
            assert parsed["checkpoint"]["plain_note"] == plain_msg
            # URL 後ろの無害な行途中テキストは壊さない
            assert parsed["custom_note"] == "See https://h/v1?model=x authorization: note about auth"

    # 4. 冪等性と許可リスト一元化
    once = core.redact_sensitive_text(inline_query_exc)
    assert core.redact_sensitive_text(once) == once
    assert core.redact_sensitive_text(plain_msg) == plain_msg
    assert hasattr(core, "SAFE_DIAGNOSTIC_URL_QUERY_KEYS")
    assert hasattr(core, "is_safe_diagnostic_query_param")
    assert main._is_safe_diagnostic_query_param("model") is True
    assert main._is_safe_diagnostic_query_param("api-version") is True
    assert main._is_safe_diagnostic_query_param("key") is False


def test_url_span_boundaries_and_fragments_redacted_cleanly():
    """監査6 2回目の戻し対応 (a)(b)(c): URL境界・#断片優先除去・冪等性。"""
    # (a) 引用符とカンマで隣接する2つのURL: K1 が消え model=m と2つ目のURL・間の文字が残る
    adjacent = "'https://a/?key=K1','https://b/?model=m'"
    out_adjacent = core.redact_sensitive_text(adjacent)
    assert "K1" not in out_adjacent
    assert out_adjacent == "'https://a/?key=REDACTED','https://b/?model=m'"

    # (b) 括弧・引用符・山括弧・角括弧・波括弧・末尾区切りで切れ、閉じ記号が残る
    assert core.redact_sensitive_text("(see https://h/p?token=K2)") == "(see https://h/p?token=REDACTED)"
    assert core.redact_sensitive_text("<https://h/p?token=K2>") == "<https://h/p?token=REDACTED>"
    assert core.redact_sensitive_text("[https://h/p?token=K2]") == "[https://h/p?token=REDACTED]"
    assert core.redact_sensitive_text("{https://h/p?token=K2}") == "{https://h/p?token=REDACTED}"
    assert core.redact_sensitive_text("`https://h/p?token=K2`") == "`https://h/p?token=REDACTED`"
    assert core.redact_sensitive_text("see https://h/p?token=K2.") == "see https://h/p?token=REDACTED."

    # (c) #断片はクエリより先に確定して捨てる: #frag?key=K3 と ?key=K4#x のどちらも残らない
    out_frag_first = core.redact_sensitive_text("https://h/p#frag?key=K3")
    assert "K3" not in out_frag_first
    assert "frag" not in out_frag_first
    assert out_frag_first == "https://h/p"

    out_query_first = core.redact_sensitive_text("https://h/p?key=K4#x")
    assert "K4" not in out_query_first
    assert "#x" not in out_query_first
    assert out_query_first == "https://h/p?key=REDACTED"

    # 冪等性: [REDACTED]@ を含む伏せ済みURLを再実行しても崩れず、api-key 付きも生値が残らず冪等
    combined = "err: https://user:pass@h/p?key=K1&model=m#frag"
    once = core.redact_sensitive_text(combined)
    assert once == "err: https://[REDACTED]@h/p?key=REDACTED&model=m"
    assert core.redact_sensitive_text(once) == once
    combined_ak = "err: https://user:pass@h/p?api-key=K1&model=m#frag"
    once_ak = core.redact_sensitive_text(combined_ak)
    assert "K1" not in once_ak
    assert core.redact_sensitive_text(once_ak) == once_ak


def test_url_span_redaction_stays_linear_on_200kb_adversarial_inputs():
    """監査6 2回目の戻し対応 (d): 番兵衝突風の長文字列や大量URLの 200KB 入力でも線形時間で終わる。"""
    import time

    # 1. 長い __PLTU__ 様プレフィックス + 大量の a://b?k=1（約 200KB）
    sentinel_like = "__PLTU__" + "_" * 20_000 + " " + ("a://b?k=1 " * 18_000)
    # 2. 大量の a://b? 反復（約 200KB）
    many_urls = "a://b? " * 28_000
    # 3. スキーム無効（英字なし）の大量 :// 反復（約 200KB）
    many_invalid = ("1" * 10 + ":// ") * 14_000

    for sample in (sentinel_like, many_urls, many_invalid):
        t0 = time.perf_counter()
        out = core.redact_sensitive_text(sample)
        elapsed = time.perf_counter() - t0
        assert elapsed < 2.0, f"non-linear slowdown: {elapsed:.3f}s for len={len(sample)}"
        assert "k=1" not in out


def test_ipv6_url_authority_and_header_before_url_redaction():
    """監査6 3回目の戻し対応 (a)(b)(c): IPv6 authority 対応と全文先行ヘッダー伏せ。"""
    import time

    # (a) IPv6 リテラル authority を含む URL: K5 が消え model=m が残る
    out_v6 = core.redact_sensitive_text("https://[::1]:8080/p?key=K5&model=m")
    assert "K5" not in out_v6
    assert out_v6 == "https://[::1]:8080/p?key=REDACTED&model=m"
    assert core.redact_sensitive_text(out_v6) == out_v6

    out_v6_auth = core.redact_sensitive_text("https://user:pass@[::1]:8080/p?key=K5&model=m")
    assert "K5" not in out_v6_auth
    assert "pass" not in out_v6_auth
    assert out_v6_auth == "https://[REDACTED]@[::1]:8080/p?key=REDACTED&model=m"

    # (b) 括弧内の IPv6 URL: 閉じ括弧が残り K6 が消える
    out_paren_v6 = core.redact_sensitive_text("(https://[2001:db8::1]/v1?token=K6)")
    assert "K6" not in out_paren_v6
    assert out_paren_v6 == "(https://[2001:db8::1]/v1?token=REDACTED)"
    # 非 authority の [ ] は従来どおり終端
    assert core.redact_sensitive_text("[https://h/p?token=K6]") == "[https://h/p?token=REDACTED]"

    # (c) ヘッダー値全体の伏せが URL 区間分割より先に効く
    out_bearer = core.redact_sensitive_text("Authorization: Bearer K7 https://h/p?model=m")
    assert "K7" not in out_bearer
    assert out_bearer == "Authorization: [REDACTED] https://h/p?model=m"

    out_auth_url = core.redact_sensitive_text("Authorization: https://u:K8@h/p")
    assert "K8" not in out_auth_url
    assert out_auth_url == "Authorization: [REDACTED]"

    out_quoted_hdr = core.redact_sensitive_text('x-api-key: "https://h/p?key=K9"')
    assert "K9" not in out_quoted_hdr
    assert out_quoted_hdr == 'x-api-key: "[REDACTED]"'

    # 不正な未閉じ '[' 反復（200KB）でも線形時間で終わる
    t0 = time.perf_counter()
    core.redact_sensitive_text("a://[" * 40_000)
    assert time.perf_counter() - t0 < 2.0


def test_header_value_ipv6_url_redacted_as_whole_while_plain_token_delimiter_preserved():
    """監査6 4回目の戻し対応 (a)(b)(c): ヘッダー/Bearer 値が IPv6 URL でも一体で伏せ、通常値の区切りは維持。"""
    import time

    # (a) 未引用の Authorization/Bearer/x-api-key 値が IPv6 URL でも ']' で切れず K9/K10/K11 が残らない
    out_auth_v6 = core.redact_sensitive_text("Authorization: Bearer https://[::1]:8080/p?key=K9&model=m")
    assert "K9" not in out_auth_v6
    assert out_auth_v6 == "Authorization: [REDACTED]"

    out_xkey_v6 = core.redact_sensitive_text("x-api-key: https://[2001:db8::1]/v1?token=K10")
    assert "K10" not in out_xkey_v6
    assert out_xkey_v6 == "x-api-key: [REDACTED]"

    out_bearer_v6 = core.redact_sensitive_text("Bearer https://[::1]:8080/p?key=K11")
    assert "K11" not in out_bearer_v6
    assert out_bearer_v6 == "Bearer [REDACTED]"

    # (b) 対照: URL でない通常値の終端（カンマ等）は従来どおり不変
    assert core.redact_sensitive_text("Authorization: Bearer sk-test-DUMMY, next") == "Authorization: [REDACTED], next"
    assert core.redact_sensitive_text("Bearer sk-test-DUMMY, next") == "Bearer [REDACTED], next"

    # (c) 200KB 長行でも線形時間
    for sample in ("Authorization: " + "a" * 200_000, "Bearer " + "a" * 200_000):
        t0 = time.perf_counter()
        core.redact_sensitive_text(sample)
        assert time.perf_counter() - t0 < 2.0


def test_scheme_userinfo_stays_within_authority_before_query_and_fragment():
    """監査6 5回目の戻し対応 (a)(b)(c): scheme 付き userinfo 走査を authority 内(? # 手前)に限定。"""
    import time

    # (a) パス省略URLのクエリ・断片に生の @ があっても ? / # を越えず、クエリ・断片・userinfo をすべて伏せる
    out_q = core.redact_sensitive_text("https://h?x=a@b&key=K12")
    assert "K12" not in out_q
    assert out_q == "https://h?x=REDACTED&key=REDACTED"

    out_f = core.redact_sensitive_text("https://h#f@x?key=K13")
    assert "K13" not in out_f
    assert "f@x" not in out_f
    assert out_f == "https://h"

    out_both = core.redact_sensitive_text("https://u:p@h?x=a@b&token=K14")
    assert "K14" not in out_both
    assert "u:p" not in out_both
    assert out_both == "https://[REDACTED]@h?x=REDACTED&token=REDACTED"

    # (b) 対照: 通常の scheme://u:K15@h/p?model=m は従来どおり K15 が消え model=m が残る
    out_ctrl = core.redact_sensitive_text("https://u:K15@h/p?model=m")
    assert "K15" not in out_ctrl
    assert out_ctrl == "https://[REDACTED]@h/p?model=m"
    assert core.redact_sensitive_text(out_ctrl) == out_ctrl

    # (c) 200KB 長行でも線形時間
    t0 = time.perf_counter()
    core.redact_sensitive_text("https://h?x=a@b&key=K12 " * 8_000)
    assert time.perf_counter() - t0 < 2.0


def test_schemeless_userinfo_with_query_redacts_userinfo_and_query_preserving_plain_text():
    """監査6b (a)(b)(c)(d): 方式なし user:pass@host?query で認証部と非許可クエリを伏せ、非対象文は維持。"""
    import time

    # (a) 方式なし接続先のポート・パス無しクエリ付き、およびポート/パス+クエリ・断片・括弧
    out_q = core.redact_sensitive_text("user:K16@host?key=K17&model=m")
    assert "K16" not in out_q and "K17" not in out_q
    assert out_q == "[REDACTED]@host?key=REDACTED&model=m"
    assert core.redact_sensitive_text(out_q) == out_q

    out_port_q = core.redact_sensitive_text("user:K16@host:8080?key=K17&api_version=2024-02-01#frag")
    assert "K16" not in out_port_q and "K17" not in out_port_q and "frag" not in out_port_q
    assert out_port_q == "[REDACTED]@host:8080?key=REDACTED&api_version=2024-02-01"

    out_path_q = core.redact_sensitive_text("user:K16@host/v1?key=K17&model=m")
    assert "K16" not in out_path_q and "K17" not in out_path_q
    assert out_path_q == "[REDACTED]@host/v1?key=REDACTED&model=m"

    assert core.redact_sensitive_text("(user:K16@host?key=K17&model=m)") == "([REDACTED]@host?key=REDACTED&model=m)"

    # (b) 自由文の中で K18・K19 が消え、前後の文が残る
    out_inline = core.redact_sensitive_text("failed for user:K18@api.example.com?token=K19 retry")
    assert "K18" not in out_inline and "K19" not in out_inline
    assert out_inline == "failed for [REDACTED]@api.example.com?token=REDACTED retry"

    # (c) 対照: userinfo の無い host?key=x や普通の文 a:b@c 等は不変
    assert core.redact_sensitive_text("host?key=x") == "host?key=x"
    assert core.redact_sensitive_text("a:b@c") == "a:b@c"
    assert core.redact_sensitive_text("contact someone@example.com?subject=hi") == "contact someone@example.com?subject=hi"

    # (d) 200KB 長行でも線形時間
    t0 = time.perf_counter()
    out_long = core.redact_sensitive_text("user:K16@host?key=K17 " * 9_000)
    assert time.perf_counter() - t0 < 2.0
    assert "K16" not in out_long and "K17" not in out_long


def test_schemeless_enclosed_repeated_urls_stay_linear_and_redacted():
    """監査6b 戻し対応 (a)(b): 囲まれた方式なし接続先を 1 万回連続並べた行でも線形時間で全要素を伏せる。"""
    import time

    cases = [
        ("(u:K20@h?k=v) " * 10_000, "([REDACTED]@h?k=REDACTED) "),
        ("[u:K21@h/p?k=v] " * 10_000, "[[REDACTED]@h/p?k=REDACTED] "),
        ("(u:K20@h?k=v)," * 10_000, "([REDACTED]@h?k=REDACTED),"),
        ("[u:K21@h/p?k=v]," * 10_000, "[[REDACTED]@h/p?k=REDACTED],"),
    ]
    for sample, expected_unit in cases:
        t0 = time.perf_counter()
        out = core.redact_sensitive_text(sample)
        elapsed = time.perf_counter() - t0
        assert elapsed < 2.0, f"non-linear slowdown: {elapsed:.3f}s"
        assert "K20" not in out and "K21" not in out and "=v" not in out
        assert out == expected_unit * 10_000


def test_allowlisted_query_values_require_safe_characters():
    """監査6b 2回目の戻し対応 (a)(b)(c): 許可クエリ名でも安全な文字だけの値のみ残し、境界不明な値は REDACTED。"""
    # (a) 裸のカンマ区切りで後続接続先が model 値に続いた場合も K22・K23 が残らない
    out_comma = core.redact_sensitive_text("u:K22@h?model=x,u2:K23@h2?k=v")
    assert "K22" not in out_comma and "K23" not in out_comma
    assert out_comma == "[REDACTED]@h?model=REDACTED"

    # (b) 方式付き URL でも @ 等を含む許可クエリ値は REDACTED にして K24 が残らない
    out_at = core.redact_sensitive_text("https://h/p?model=a@b:K24")
    assert "K24" not in out_at
    assert out_at == "https://h/p?model=REDACTED"

    # (c) 対照: 安全な文字集合のモデル名・API バージョンはそのまま残る
    assert core.redact_sensitive_text("https://h/p?model=gpt-4o-mini&api_version=2024-02-01") == (
        "https://h/p?model=gpt-4o-mini&api_version=2024-02-01"
    )
    assert core.redact_sensitive_text("https://h/p?model=llama3:8b") == "https://h/p?model=llama3:8b"
    assert core.redact_sensitive_text("https://h/p?model=org/model-1") == "https://h/p?model=org/model-1"
    assert core.redact_sensitive_text("u:K22@h?model=org/model-1&api_version=2024-02-01") == (
        "[REDACTED]@h?model=org/model-1&api_version=2024-02-01"
    )


def test_unsafe_query_param_names_are_redacted_as_whole():
    """監査6b 3回目の戻し対応 (a)(b)(c): クエリ項目名が安全文字以外を含む場合は名前ごと REDACTED にする。"""
    import time

    # (a) クエリ項目名側に後続の接続先が紛れ込んだ場合も K25〜K27 が残らない
    out_schemeless = core.redact_sensitive_text("u:K25@h?a=1&u2:K26@h2?k=v")
    assert "K25" not in out_schemeless and "K26" not in out_schemeless
    assert out_schemeless == "[REDACTED]@h?a=REDACTED&REDACTED"
    assert core.redact_sensitive_text(out_schemeless) == out_schemeless

    out_scheme = core.redact_sensitive_text("https://h/p?x=1&u:K27@h2=v")
    assert "K27" not in out_scheme
    assert out_scheme == "https://h/p?x=REDACTED&REDACTED"
    assert core.redact_sensitive_text(out_scheme) == out_scheme

    # (b) 対照: 安全な項目名は従来どおり（非許可は 名前=REDACTED、許可名＋安全な値は保持）
    assert core.redact_sensitive_text("https://h/p?key=K&model=gpt-4.1") == (
        "https://h/p?key=REDACTED&model=gpt-4.1"
    )
    assert core.redact_sensitive_text("u:K25@h?key=K&model=gpt-4.1") == (
        "[REDACTED]@h?key=REDACTED&model=gpt-4.1"
    )

    # (c) 200KB 長行でも線形時間
    t0 = time.perf_counter()
    out_long = core.redact_sensitive_text("u:K25@h?a=1&u2:K26@h2?k=v " * 8_000)
    assert time.perf_counter() - t0 < 2.0
    assert "K25" not in out_long and "K26" not in out_long


def test_schemeless_host_without_userinfo_redacts_query_preserving_plain_text():
    """監査6c: userinfo も scheme も無い接続先のクエリ値を伏せ、許可値・通常文の ? は保つ。"""
    # PM 現象例: FQDN + ?key / FQDN + /path + ?api_key&model
    out_fqdn = core.redact_sensitive_text("endpoint host.example?key=FAKEKEY123")
    assert "FAKEKEY123" not in out_fqdn
    assert out_fqdn == "endpoint host.example?key=REDACTED"
    assert core.redact_sensitive_text(out_fqdn) == out_fqdn

    out_api_key = core.redact_sensitive_text("api.example.com/v1?api_key=FAKE&model=x")
    assert "FAKE" not in out_api_key
    assert core.redact_sensitive_text(out_api_key) == out_api_key

    out_token_model = core.redact_sensitive_text("api.example.com/v1?token=FAKE&model=x")
    assert "FAKE" not in out_token_model
    assert out_token_model == "api.example.com/v1?token=REDACTED&model=x"
    assert core.redact_sensitive_text(out_token_model) == out_token_model

    out_model_first = core.redact_sensitive_text("api.example.com/v1?model=x&api_key=FAKE")
    assert "FAKE" not in out_model_first
    assert out_model_first == "api.example.com/v1?model=x&api_key=REDACTED"
    assert core.redact_sensitive_text(out_model_first) == out_model_first

    # localhost / IPv4 / IPv6 / ポート付き / プロトコル相対 // / key=URL / 囲み記号・末尾句読点 / #断片
    assert core.redact_sensitive_text("localhost:11434/v1?key=FAKE&api_version=2024-02-01#frag") == (
        "localhost:11434/v1?key=REDACTED&api_version=2024-02-01"
    )
    assert core.redact_sensitive_text("localhost?token=FAKE") == "localhost?token=REDACTED"
    assert core.redact_sensitive_text("127.0.0.1:8080/v1?auth=FAKE&model=gpt-4o-mini") == (
        "127.0.0.1:8080/v1?auth=REDACTED&model=gpt-4o-mini"
    )
    assert core.redact_sensitive_text("[::1]:8080/v1?key=FAKE&model=m") == "[::1]:8080/v1?key=REDACTED&model=m"
    assert core.redact_sensitive_text("proxy:8080?key=FAKE") == "proxy:8080?key=REDACTED"
    assert core.redact_sensitive_text("//api.example.com/v1?key=FAKE&model=m") == (
        "//api.example.com/v1?key=REDACTED&model=m"
    )
    assert core.redact_sensitive_text("url=api.example.com/v1?key=FAKE") == "url=api.example.com/v1?key=REDACTED"
    assert core.redact_sensitive_text("(host.example?key=FAKE), [api.example.com/v1?token=FAKE].") == (
        "(host.example?key=REDACTED), [api.example.com/v1?token=REDACTED]."
    )
    assert core.redact_sensitive_text("接続先：host.example?key=FAKE") == "接続先：host.example?key=REDACTED"
    assert core.redact_sensitive_text("//[::1]:8080/v1?key=FAKE&model=m") == "//[::1]:8080/v1?key=REDACTED&model=m"
    assert core.redact_sensitive_text("https://a.example/v1?key=S1 and b.example/v2?key=S2&model=m") == (
        "https://a.example/v1?key=REDACTED and b.example/v2?key=REDACTED&model=m"
    )

    # 危ない項目名・危ない許可値（6b と一貫）
    out_unsafe_name = core.redact_sensitive_text("host.example?a=1&u2:K80@h2=v")
    assert "K80" not in out_unsafe_name
    assert out_unsafe_name == "host.example?a=REDACTED&REDACTED"

    out_unsafe_val = core.redact_sensitive_text("host.example?model=x,host2.example?k=K81")
    assert "K81" not in out_unsafe_val
    assert out_unsafe_val == "host.example?model=REDACTED"

    out_at_val = core.redact_sensitive_text("host.example?model=a@b:K82")
    assert "K82" not in out_at_val
    assert out_at_val == "host.example?model=REDACTED"

    # 対照: 通常の文中の ?・メール・バージョン番号・時刻・単一語・ファイルパスは誤って伏せない
    for plain in (
        "host?key=x",
        "contact someone@example.com?subject=hi",
        "Did you check README.md? Yes.",
        "Is v0.13.8?",
        "v0.13.8?yes=1",
        "config.json?確認",
        "12:34?56",
        "What?really",
        "/Users/foo/file.txt?a=1",
    ):
        assert core.redact_sensitive_text(plain) == plain


def test_schemeless_host_query_redaction_stays_linear_on_long_inputs():
    """監査6c: 長い入力・大量の ? や囲み記号の連続でも二乗時間にならず線形時間で終わる。"""
    import time

    samples = [
        ("(host.example?key=FAKEKEY123) " * 8_000, True),
        ("[api.example.com/v1?k=FAKE], " * 8_000, True),
        ("a" * 100_000 + "?" * 100_000, False),
        ("a.b?" * 50_000, False),
        ("example.com" + "?!" * 50_000, False),
        ("a:" * 50_000 + "host.example?k=FAKE", True),
        ("api.example.com/v1?next=https://b.example/p " * 4_000, False),
    ]
    for sample, has_secret in samples:
        t0 = time.perf_counter()
        out = core.redact_sensitive_text(sample)
        elapsed = time.perf_counter() - t0
        assert elapsed < 2.0, f"non-linear slowdown: {elapsed:.3f}s for len={len(sample)}"
        if has_secret:
            assert "FAKE" not in out


def test_schemeless_redaction_stop_fixes_idempotency_fragment_prefix_at_ipv4mapped_and_extras():
    """監査6c 戻し対応: 停止1(二重適用冪等+FAKE消去)・停止2(?#断片)・停止3(label:/パス内@/IPv4射影IPv6)・末尾ドット/Punycode/?!。"""
    # 停止1: クエリ値内に scheme:// が続く場合も1スパンで伏せ、1回目でFAKE消去・2回目も冪等
    stop1_cases = [
        ("api.example.com/v1?next=https://b.example/p", "api.example.com/v1?next=REDACTED"),
        ("api.example.com/v1?k=FAKEhttps://b.example/p", "api.example.com/v1?k=REDACTED"),
        (
            "api.example.com/v1?a=1&next=https://b.example/p?secret=S1#frag",
            "api.example.com/v1?a=REDACTED&next=REDACTED",
        ),
        ("host?next=https://b.example/p?k=FAKE", "host?next=https://b.example/p?k=REDACTED"),
    ]
    for raw, expected in stop1_cases:
        out1 = core.redact_sensitive_text(raw)
        assert out1 == expected
        assert "FAKE" not in out1 and "S1" not in out1
        assert core.redact_sensitive_text(out1) == out1

    # 停止2: ?# 断片（? の直後が # でも # 以降を落とす）
    for raw, expected in [
        ("api.example.com/v1?#access_token=FAKE43", "api.example.com/v1?"),
        ("host.example?#secret", "host.example?"),
    ]:
        out1 = core.redact_sensitive_text(raw)
        assert out1 == expected
        assert "FAKE43" not in out1 and "secret" not in out1
        assert core.redact_sensitive_text(out1) == out1

    # 停止3-①: 半角 : 直後のラベル前置とパス内 :（Gemini API 形式）
    colon_cases = [
        ("url:host.example?key=FAKE", "url:host.example?key=REDACTED"),
        ("endpoint:api.example.com/v1?key=FAKE&model=m", "endpoint:api.example.com/v1?key=REDACTED&model=m"),
        ("target:localhost:11434/v1?key=FAKE", "target:localhost:11434/v1?key=REDACTED"),
        ("proxy:127.0.0.1:8080/v1?key=FAKE", "proxy:127.0.0.1:8080/v1?key=REDACTED"),
        ("proxy:[::1]:8080/v1?key=FAKE", "proxy:[::1]:8080/v1?key=REDACTED"),
        ("接続先:host.example?key=FAKE", "接続先:host.example?key=REDACTED"),
        (
            "generativelanguage.googleapis.com/v1beta/models/gemini-2.5-pro:generateContent?key=FAKE",
            "generativelanguage.googleapis.com/v1beta/models/gemini-2.5-pro:generateContent?key=REDACTED",
        ),
        ("proxy:8080?key=FAKE", "proxy:8080?key=REDACTED"),
    ]
    for raw, expected in colon_cases:
        out1 = core.redact_sensitive_text(raw)
        assert out1 == expected
        assert "FAKE" not in out1
        assert core.redact_sensitive_text(out1) == out1

    # 停止3-②: パス内の @
    for raw, expected in [
        ("api.example.com/@org/v1?key=FAKE59", "api.example.com/@org/v1?key=REDACTED"),
        ("endpoint:api.example.com/@org/v1?key=FAKE59&model=m", "endpoint:api.example.com/@org/v1?key=REDACTED&model=m"),
    ]:
        out1 = core.redact_sensitive_text(raw)
        assert out1 == expected
        assert "FAKE59" not in out1
        assert core.redact_sensitive_text(out1) == out1

    # 停止3-③: IPv4 射影 IPv6
    for raw, expected in [
        ("[::ffff:127.0.0.1]:8080/v1?key=FAKE", "[::ffff:127.0.0.1]:8080/v1?key=REDACTED"),
        ("//[::ffff:192.0.2.1]/v1?key=FAKE&model=m", "//[::ffff:192.0.2.1]/v1?key=REDACTED&model=m"),
        ("proxy:[::ffff:127.0.0.1]:8080/v1?key=FAKE", "proxy:[::ffff:127.0.0.1]:8080/v1?key=REDACTED"),
    ]:
        out1 = core.redact_sensitive_text(raw)
        assert out1 == expected
        assert "FAKE" not in out1
        assert core.redact_sensitive_text(out1) == out1

    # 追加: 末尾ドット FQDN・Punycode TLD
    for raw, expected in [
        ("api.example.com.?key=FAKE", "api.example.com.?key=REDACTED"),
        ("example.xn--p1ai?key=FAKE", "example.xn--p1ai?key=REDACTED"),
        ("api.example.xn--q9jyb4c/v1?key=FAKE&model=m", "api.example.xn--q9jyb4c/v1?key=REDACTED&model=m"),
    ]:
        out1 = core.redact_sensitive_text(raw)
        assert out1 == expected
        assert "FAKE" not in out1
        assert core.redact_sensitive_text(out1) == out1

    # 対照: 誤爆してはいけない通常文・メール・時刻・単一語末尾ドット・?! / ??・ファイルパス
    for plain in (
        "12:34?56",
        "err:12:34?56",
        "contact someone@example.com?subject=hi",
        "mailto:someone@example.com?subject=hi",
        "err:someone@example.com?subject=hi",
        "url:/Users/foo/file.txt?a=1",
        "v0.13.8?#1",
        "host?#1",
        "README.md?!",
        "example.com?!",
        "example.com??",
        "foo.?key=x",
    ):
        assert core.redact_sensitive_text(plain) == plain
