import translator_core as core

def test_no_resend_when_standalone_qa_gets_blank_answer(tmp_path, monkeypatch):
    src = tmp_path / "s_l_english.yml"
    dst = tmp_path / "s_l_japanese.yml"
    src.write_text('l_english:\n a:0 "EU"\n')
    dst.write_text('l_japanese:\n a:0 "@@9@@"\n')
    before = dst.read_bytes()
    calls = []
    def translate(*a, **kw):
        calls.append(1)
        return [" "]
    monkeypatch.setattr(core, "translate_batch", translate)
    result = core.qa_file_with_auto_repair(dst, src)
    assert len(calls) == 1
    assert dst.read_bytes() == before and result["final_errors"] == 1
