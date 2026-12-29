from queue import Queue
import pytest
import translator_core as c
import main


@pytest.mark.parametrize("lang", list(c.TARGET_LANGUAGES))
def test_applied_empty_removes_terms_and_notes_on_next_request(tmp_path,monkeypatch,lang):
    src=tmp_path/"mod_l_french.yml" if lang=="english" else tmp_path/"mod_l_english.yml"
    src.write_text(('l_french:' if lang=="english" else 'l_english:')+'\n a:0 "Bank one"\n b:0 "Bank two"\n')
    base=tmp_path/"terms.json"
    path=c.glossary_path_for_language(base,lang)
    terms={"Bank":"Marker"}
    meta={"Bank":{"note":"Private"}}
    c.save_json(path,terms)
    c.save_json(c.glossary_variants_path(path),meta)
    ctrl=c.TranslationController()
    ctrl.update_runtime_settings(glossary_path=str(base))
    seen=[]
    def batch(url,model,jobs,source,glossary,*args,**kw):
        seen.append((url,glossary,kw["term_meta"]))
        ctrl.update_runtime_settings(glossary_path="",url="https://new.invalid")
        return [{"korean":"은행","russian":"Банк","simp_chinese":"银行","japanese":"銀行"}.get(lang,"Banque")]
    monkeypatch.setattr(c,"translate_batch",batch)
    c.run_translation(src,tmp_path/"out",batch_size=1,workers=1,controller=ctrl,url="https://old.invalid",
                      target_lang=lang,glossary_path=path,auto_qa=False)
    assert seen==[("https://old.invalid",terms,meta),("https://new.invalid",{}, {})]


@pytest.mark.parametrize("basis",[True,False])
@pytest.mark.parametrize("action",["clear","keep","change"])
def test_auto_qa_uses_applied_glossary(tmp_path,monkeypatch,basis,action):
    language="simp_chinese" if basis else "english"
    src=tmp_path/f"mod_l_{language}.yml"
    src.write_text(f'l_{language}:\n a:0 "Bank"\n')
    ctrl=c.TranslationController()
    for stem in ["old","new"]:
        path=tmp_path/f"{stem}.json"
        c.save_json(path,{"Bank":stem})
        c.save_json(c.glossary_variants_path(path),{"Bank":{"note":stem}})
    def batch(*args,**kw):
        ctrl.update_runtime_settings(glossary_path={"keep":None,"change":str(path),"clear":""}[action])
        return ["銀行"]
    captured=[]
    def check(*args,**kw):
        captured.append((kw["glossary"],kw["term_meta"]))
        return dict(issues=[],repaired=0,events=[],initial_errors=0,final_errors=0)
    monkeypatch.setattr(c,"translate_batch",batch)
    monkeypatch.setattr(c,"qa_file_with_auto_repair",check)
    run=c.run_chinese_basis_translation if basis else c.run_translation
    run(src,tmp_path/"out",glossary_path=tmp_path/"old.json",auto_qa=True,controller=ctrl)
    term="old" if action=="keep" else "new"
    assert captured==[({}, {}) if action=="clear" else ({"Bank":term},{"Bank":{"note":term}})]


@pytest.mark.parametrize("lang",["japanese","korean","french"])
def test_direct_path_and_base(tmp_path,lang):
    base=tmp_path/"terms.json"
    direct=tmp_path/f"terms_{lang}.json"
    direct.write_text("{}")
    base.write_text("{}")
    assert main._existing_language_glossary(direct,lang)==direct
    assert main._existing_language_glossary(base,lang)==(base if lang=="japanese" else direct)


def test_explicit_other_language_is_not_a_default(tmp_path):
    path=tmp_path/"terms_korean.json"
    path.write_text("{}")
    assert not main._existing_language_glossary(path,"japanese")

def test_missing_dictionary_notifies_before_run(tmp_path):
    events = Queue()
    assert main._queue_glossary(events,"normal_log",tmp_path/"missing.json","korean") is None
    assert main.i18n.t("glossary.without") in events.get_nowait()[1]
