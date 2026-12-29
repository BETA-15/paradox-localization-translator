from pathlib import Path
from urllib.error import HTTPError

import pytest
import translator_core as core


@pytest.mark.parametrize("provider", ["OpenAI", "Anthropic", "Gemini"])
def test_echoed_credential_absent_from_activity_and_reports(tmp_path, monkeypatch, capsys, provider):
    marker = "SyntheticMarkerForReview"
    def denied(request, timeout):
        assert any(marker in value for _, value in request.header_items())
        raise HTTPError(request.full_url, 401, "Rejected " + marker, {}, None)
    monkeypatch.setattr(core._DEFAULT_OPENER, "open", denied)
    monkeypatch.setattr(core.time, "sleep", lambda seconds: None)
    events = []
    source = tmp_path / "mod_l_english.yml"
    source.write_text('l_english:\n a:0 "Open the gate"\n')
    out = tmp_path / "out"
    result = core.run_translation(source, out, provider=provider, model="model",
        url="https://example.invalid/v1", api_key=marker, auto_qa=True,
        controller=core.TranslationController(progress_callback=events.append))
    assert result["failed"] == 1
    reports = [Path(result[key]).read_text() for key in ("error_report", "qa_report")]
    assert "401" in reports[0]
    assert all(marker not in text for text in reports)
    assert marker not in str(events)
    assert marker not in capsys.readouterr().out


def test_authenticated_http_reason_is_not_trusted(monkeypatch):
    from urllib.request import Request
    def denied(request, timeout):
        raise HTTPError(request.full_url, 401, "Rejected fake%2Fmarker", {}, None)
    monkeypatch.setattr(core._DEFAULT_OPENER, "open", denied)
    req = Request("https://example.invalid", headers={"Authorization": "Bearer fake/marker"})
    with pytest.raises(HTTPError) as caught:
        core._urlopen(req, timeout=1)
    assert caught.value.code == 401
    assert "fake" not in str(caught.value)


def test_authenticated_non_http_failure_hides_reason(monkeypatch):
    from urllib.error import URLError
    from urllib.request import Request
    def refused(request, timeout):
        raise URLError("fake%2Fmarker")
    monkeypatch.setattr(core._DEFAULT_OPENER, "open", refused)
    req = Request("https://example.invalid", headers={"Authorization": "Bearer fake/marker"})
    with pytest.raises(URLError) as caught:
        core._urlopen(req, timeout=1)
    assert "fake" not in str(caught.value)
