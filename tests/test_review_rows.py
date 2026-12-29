import pytest
import translator_core as core


@pytest.mark.parametrize("reply", ["0|||門を開く", "0|||門を開く\n1|||", "0|||門を開く\n1|||   "])
def test_incomplete_response_never_cached_as_success(tmp_path, monkeypatch, reply):
    source = tmp_path / "mod_l_english.yml"
    source.write_text('l_english:\n a:0 "Open the gate"\n b:0 "War"\n')
    answers = iter([reply, "0|||戦争"])
    monkeypatch.setattr(core, "call_llm_raw", lambda *a, **kw: next(answers))
    out = tmp_path / "out"
    result = core.run_translation(source, out, auto_qa=False)
    assert result["failed"] == 1
    assert list(core.load_cache(result["cache"]).values()) == ["門を開く"]
    assert core.run_translation(source, out, auto_qa=False)["jobs"] == 1
    assert core.parse_localization_file(out / "japanese/mod_l_japanese.yml")[1]["b"] == "戦争"


def test_resume_rejects_old_blank_cache():
    assert not core.cache_entry_is_valid("War", "", "english")
    assert core.cache_entry_is_valid("War", "War", "english")


def test_qa_leaves_intentional_empty_entries_alone(tmp_path, monkeypatch):
    src = tmp_path / "s_l_english.yml"
    dst = tmp_path / "s_l_japanese.yml"
    src.write_text('l_english:\n a:0 "..."\n b:0 "OK"\n')
    dst.write_text('l_japanese:\n a:0 ""\n b:0 ""\n')
    before = dst.read_bytes()
    sent = []
    def translate(url, model, jobs, *a, **kw):
        sent.extend(j["key"] for j in jobs)
        return ["訳"] * len(jobs)
    monkeypatch.setattr(core, "translate_batch", translate)
    core.qa_file_with_auto_repair(dst, src)
    assert not sent and dst.read_bytes() == before
@pytest.mark.parametrize("old", [True, False])
@pytest.mark.parametrize("broken", ["", "変数のない訳"])
def test_reject_newly_invalid_lines_without_automatic_resends(tmp_path, monkeypatch, old, broken):
    src = tmp_path / "s_l_english.yml"
    value = "Give $A$ to $B$"
    src.write_text(f'l_english:\n a:0 "{value}"\n')
    cache = tmp_path / "cache.json"
    if old:
        core.save_cache(cache, {core.translation_cache_key("Ollama", "m", "General", "english", value): broken})
    sent = []
    def translate(*a, **kw):
        sent.append(1)
        return [broken]
    monkeypatch.setattr(core, "translate_batch", translate)
    result = core.run_translation(src, tmp_path / "out", model="m", cache_path=cache, auto_qa=True)
    assert result["failed"] == 1
    assert len(sent) == (0 if old else 1)
