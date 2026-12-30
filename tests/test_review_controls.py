"""追加の非通信対照試験。実サーバー・画面・実データ不要。"""
from urllib.request import Request

import pytest
import translator_core as core


@pytest.mark.parametrize("basis", [True, False])
def test_stop_at_first_batch_then_resume_only_second(tmp_path, monkeypatch, basis):
    lang = "simp_chinese" if basis else "english"
    run = core.run_chinese_basis_translation if basis else core.run_translation
    source = tmp_path / f"file_l_{lang}.yml"
    a, b = ("打开大门", "关闭大门") if basis else ("Open the gate", "Close the gate")
    source.write_text(f'l_{lang}:\n a:0 "{a}"\n b:0 "{b}"\n')
    out = tmp_path / "out"
    target = out / "japanese/file_l_japanese.yml"
    target.parent.mkdir(parents=True)
    old = b'l_japanese:\n a:0 "old"\n'
    target.write_bytes(old)
    calls = []
    controller = core.TranslationController()
    def stop(event):
        if event["kind"] == "batch":
            controller.request_stop()
    controller.progress_callback = stop
    def translate(url, model, jobs, *args, **kwargs):
        calls.append(jobs[0]["key"])
        return ["門を開く" if calls[-1] == "a" else "門を閉じる"]
    monkeypatch.setattr(core, "translate_batch", translate)
    first = run(source, out, batch_size=1, controller=controller, auto_qa=False)
    assert first["interrupted"] and calls == ["a"] and target.read_bytes() == old
    second = run(source, out, batch_size=1, auto_qa=False)
    assert not second["interrupted"] and second["failed"] == 0 and calls == ["a", "b"]
    assert core.parse_localization_file(target)[1] == {"a": "門を開く", "b": "門を閉じる"}


@pytest.mark.parametrize("other", ["https://other.invalid", "http://host.invalid", "https://host.invalid:8080"])
def test_redirect_does_not_forward_keys_or_post_body(other):
    req = Request("https://host.invalid/translate", data=b"test", headers={
        "Authorization": "Bearer marker", "x-api-key": "marker", "x-goog-api-key": "marker"})
    redirected = core._NoCrossOriginKeyRedirect().redirect_request(req, None, 302, "", {}, other + "/dest")
    assert redirected.data is None
    assert not {name.lower() for name, _ in redirected.header_items()} & set(core._API_KEY_HEADERS)
