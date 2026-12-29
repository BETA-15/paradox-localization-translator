import pytest
import translator_core as core


@pytest.mark.parametrize("exists", [False, True])
def test_runtime_glossary_respects_target(tmp_path, monkeypatch, exists):
    src = tmp_path / "s_l_english.yml"
    src.write_text('l_english:\n b:0 "Bank"\n')
    jp = tmp_path / "terms.json"
    core.save_json(jp, {"Bank": "銀行"})
    kr = core.glossary_path_for_language(jp, "korean")
    if exists:
        core.save_json(kr, {"Bank": "은행"})
    ctrl = core.TranslationController()
    ctrl.update_runtime_settings(glossary_path=str(jp))
    seen = []
    def translate(url, model, jobs, source, terms, *args, **kwargs):
        seen.append(terms)
        return ["은행"]
    monkeypatch.setattr(core, "translate_batch", translate)
    core.run_translation(src, tmp_path/"out", glossary_path=kr if exists else None, target_lang="korean",
                         controller=ctrl, auto_qa=False)
    assert seen == [({"Bank": "은행"} if exists else {})]
