import pytest
import translator_core as c


@pytest.fixture
def korean(tmp_path):
    path = tmp_path / "my_korean.json"
    c.save_json(path, {"Bank": "은행"})
    c.save_json(c.glossary_variants_path(path), {"Bank": {"variants": ["旧訳"]}})
    return path


@pytest.mark.parametrize("selected", ["korean", "base", "blank"])
def test_mixed_manual_repair_selects_each_dictionary(tmp_path, monkeypatch, korean, selected):
    base = tmp_path / "my.json"
    c.save_json(base, {"Bank": "銀行"})
    c.save_json(c.glossary_variants_path(base), {"Bank": {"note": "日本語"}})
    source = tmp_path / "source_l_english.yml"
    source.write_text('l_english:\n k:0 "Bank"\n')
    pairs, seen = [], []
    for lang in ["japanese", "korean", "japanese"]:
        target = tmp_path / f"target_l_{lang}.yml"
        target.write_text(f'l_{lang}:\n k:0 "旧訳"\n')
        pairs.append(dict(source_file=source, target_file=target, target_language=lang))
    real = c.qa_file_with_auto_repair
    def inspect(*args, **kwargs):
        seen.append((kwargs["glossary"] or {}, kwargs["term_meta"] or {}))
        return real(*args, **kwargs)
    monkeypatch.setattr(c, "qa_file_with_auto_repair", inspect)
    monkeypatch.setattr(c, "translate_batch", lambda *a, **kw: ["은행"])
    result = c.auto_repair_qa_pairs(pairs, backup_root=tmp_path / "backups",
                                    glossary_path={"korean": korean, "base": base, "blank": ""}[selected])
    assert not result["failures"]
    jp = ({"Bank": "銀行"}, {"Bank": {"note": "日本語"}}) if selected == "base" else ({}, {})
    ko = ({"Bank": "은행"}, {"Bank": {"variants": ["旧訳"]}}) if selected != "blank" else ({}, {})
    assert seen == [jp, ko, jp]


def test_japanese_unification_never_writes_korean_variants(tmp_path, korean):
    src = tmp_path / "src.yml"
    dst = tmp_path / "dst.yml"
    src.write_text('l_english:\n k:0 "Bank"\n')
    dst.write_text('l_japanese:\n k:0 "旧訳"\n')
    old = dst.read_bytes()
    assert not c.bulk_unify_qa_terms(dst, src, korean)["changed"]
    assert dst.read_bytes() == old


@pytest.mark.parametrize("basis", [True, False])
def test_core_rejects_explicit_wrong_language_before_batch_and_auto_qa(tmp_path, monkeypatch, korean, basis):
    lang = "simp_chinese" if basis else "english"
    src = tmp_path / f"mod_l_{lang}.yml"
    src.write_text(f'l_{lang}:\n k:0 "Bank"\n')
    seen = []
    def translate(url, model, jobs, source, glossary, *args, **kw):
        seen.append((glossary, kw["term_meta"]))
        return ["銀行"]
    check = c.qa_file_with_auto_repair
    def qa(*args, **kw):
        seen.append((kw["glossary"], kw["term_meta"]))
        return check(*args, **kw)
    monkeypatch.setattr(c, "translate_batch", translate)
    monkeypatch.setattr(c, "qa_file_with_auto_repair", qa)
    run = c.run_chinese_basis_translation if basis else c.run_translation
    run(src, tmp_path / "out", glossary_path=korean, auto_qa=True)
    assert seen == [({}, {}), ({}, {})]


def test_review_save_never_edits_other_language_file(korean, monkeypatch):
    from unittest.mock import Mock
    import main
    state = Mock(review_target_lang="japanese", review_target_path="dst", review_source_entries={"k": "Bank"})
    state.review_dst_var.get.return_value = "dst"
    state._selected_review_key.return_value = "k"
    state.dst_text.get.return_value = "銀行"
    state.glossary_path_var.get.return_value = str(korean)
    before = korean.read_bytes()
    monkeypatch.setattr(main.messagebox, "askyesno", lambda *a: True)
    monkeypatch.setattr(main.messagebox, "showerror", Mock())
    monkeypatch.setattr(main.messagebox, "showinfo", Mock())
    main.App.save_review_glossary_term(state)
    assert korean.read_bytes() == before
