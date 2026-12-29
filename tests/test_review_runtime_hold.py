import pytest
import translator_core as core


@pytest.mark.parametrize("chinese", [False, True])
@pytest.mark.parametrize("change", ["model", "provider", "url", "preset", "glossary_path"])
def test_invalid_reply_does_not_block_new_runtime_settings(tmp_path, monkeypatch, chinese, change):
    src = tmp_path / "src"
    src.mkdir()
    lang = "simp_chinese" if chinese else "english"
    for n in range(3):
        (src / f"{n}_l_{lang}.yml").write_text(f'l_{lang}:\n k{n}:0 "EU"\n')
    glossary = tmp_path / "terms.json"
    core.save_json(glossary, {"EU": "欧州連合"})
    controller = core.TranslationController()
    changed = dict(model="m2", provider="OpenAI", url="http://localhost:8888",
                   preset="EU4", glossary_path=str(glossary))
    def hook(event):
        if event["kind"] == "batch":
            controller.update_runtime_settings(**{change: changed[change]})
    controller.progress_callback = hook
    sent = []
    def reply(url, model, jobs, source, terms, preset, dual, ctrl, provider, *a, **kw):
        sent.append(dict(model=model, provider=provider, url=url, preset=preset, glossary_path=terms))
        return [" " if len(sent) == 1 else "欧州連合"]
    monkeypatch.setattr(core, "translate_batch", reply)
    run = core.run_chinese_basis_translation if chinese else core.run_translation
    result = run(src, tmp_path / "out", model="m", controller=controller, auto_qa=False)
    assert len(sent) == 2 and result["failed"] == 1
    assert sent[1][change] == ({"EU": "欧州連合"} if change == "glossary_path" else changed[change])
    for n in (1, 2):
        assert core.parse_localization_file(tmp_path / f"out/japanese/{n}_l_japanese.yml")[1][f"k{n}"] == "欧州連合"


def test_hold_matches_actual_context_without_persisting_endpoint(tmp_path, monkeypatch):
    src = tmp_path / "s_l_english.yml"
    src.write_text('l_english:\n a:0 "Bank"\n')
    flags, sent = set(), []
    def bad(*args, **kwargs):
        sent.append(1)
        return [" "]
    monkeypatch.setattr(core, "translate_batch", bad)
    def check(**kw):
        settings = dict(url="http://localhost", model="m", target_lang="japanese", cache={},
                        workers=1, verbose=False, review_keys=flags)
        settings.update(kw)
        core.process_file(src, tmp_path / "out.yml", **settings)
    check()
    check(url="http://localhost/")
    assert len(sent) == 1
    check(url="http://localhost:1234")
    check(preset="EU4")
    check(extra_rules="河川")
    check(dual_source=True, zh_refs={"a":"河岸"})
    check(dual_source=True, zh_refs={"a":"銀行"})
    check(target_lang="french")
    assert len(sent) == 7
    assert "localhost" not in str(flags)


def test_change_at_batch_boundary_releases_hold_from_previous_file(tmp_path, monkeypatch):
    src = tmp_path / "src"
    src.mkdir()
    (src / "0_l_english.yml").write_text('l_english:\n a:0 "EU"\n')
    (src / "1_l_english.yml").write_text('l_english:\n b:0 "UK"\n c:0 "EU"\n')
    controller = core.TranslationController()
    sent = []
    def reply(url, model, jobs, *args, **kwargs):
        sent.append((model, jobs[0]["value"]))
        if len(sent) == 2:
            controller.update_runtime_settings(model="new")
        return [[" "], ["英国"], ["欧州連合"]][len(sent) - 1]
    monkeypatch.setattr(core, "translate_batch", reply)
    result = core.run_translation(src, tmp_path / "out", model="m", batch_size=1,
                                  controller=controller, auto_qa=False)
    assert sent == [("m", "EU"), ("m", "UK"), ("new", "EU")]
    assert result["failed"] == 1
