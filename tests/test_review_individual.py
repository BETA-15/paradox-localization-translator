import pytest
import translator_core as c
import main


@pytest.fixture
def translate(tmp_path, monkeypatch):
    monkeypatch.setattr(c, "translate_batch", lambda url, model, jobs, *a, **kw: ["新訳"] * len(jobs))
    def invoke(body, old=' a:0 "旧訳"\r\n', zh=False, mod=None, previous=None):
        lang = "simp_chinese" if zh else "english"
        src = tmp_path / "localization" / lang / f"sea_l_{lang}.yml"
        src.parent.mkdir(parents=True, exist_ok=True)
        src.write_text(f"l_{lang}:\n" + body)
        out = tmp_path / "out"
        dst = out / "japanese/sea_l_japanese.yml"
        for file, text in [(dst, old), (tmp_path / "localization/japanese" / dst.name, mod)]:
            if text is not None:
                file.parent.mkdir(parents=True, exist_ok=True)
                file.write_bytes(("l_japanese:\r\n"+text).encode("utf-8-sig"))
        cache = out / "cache.json"
        if previous:
            c.save_source_manifest(cache, {"files": {src.name: {"keys": {"a": c.text_hash(previous)}}}})
        run = c.run_chinese_basis_translation if zh else c.run_translation
        result = run(src, out, cache_path=cache, auto_qa=True)
        return src, dst, result
    return invoke


@pytest.mark.parametrize("zh", [True, False])
@pytest.mark.parametrize("value", ['"Part one', 'Call "Bank', 'Wind 7'])
def test_review_both_versions_survive_even_completed_queue(translate, zh, value):
    src, dst, result = translate(f' a:0 "{value}"', zh=zh, mod=' a:0 "別の訳"')
    if value == "Wind 7":
        assert result["quote_reviews"] == 0 and "新訳" in dst.read_text()
        record, = [r for r in c.file_backups() if r["target_root"] == dst.resolve()]
        c.restore_file_backup(record)
        assert dst.read_bytes() == 'l_japanese:\r\n a:0 "旧訳"\r\n'.encode("utf-8-sig")
        return
    assert '旧訳' in dst.read_text()
    assert result["quote_reviews"] == 1
    assert main._invalid_output_problem({"status": "完了"}, [dst])
    assert not main.App._queue_item_is_completed(None, {"status": main.status_value("quote_review", count=1)})
    assert c.read_review(dst)["rows"][0]["new"] == "新訳"


def test_review_individual_and_stale(translate):
    src, dst, result = translate(' a:0 "Call "Bank"\n b:0 "Say "More"', ' a:0 "甲"\r\n b:0 "乙"\r\n')
    old = dst.read_bytes()
    assert result["quote_reviews"] == 2
    doc = c.read_review(dst)
    c.accept_review(dst, doc, "a", source=src)
    assert dst.read_bytes() == old
    with pytest.raises(ValueError):
        c.accept_review(dst, doc, "b", source=src)
    c.accept_review(dst, c.read_review(dst), "b", source=src)
    assert c.parse_localization_file(dst)[1] == {"a": "新訳", "b": "新訳"}
    assert not main._invalid_output_problem({}, [dst])


@pytest.mark.parametrize("old", [' a:0 "旧"\n a:0 "重複"', ' x:0 "不明"', ' a:0 "欠け'])
def test_review_mapping_not_known(translate, old):
    src, dst, result = translate(' a:0 "Call "Bank"', old)
    assert dst.read_bytes() == ("l_japanese:\r\n"+old).encode("utf-8-sig")
    assert c.read_review(dst)["blocked"]
    with pytest.raises(ValueError):
        c.accept_review(dst, c.read_review(dst), "a", source=src)


def test_review_new_translation_and_edit_during_review(translate):
    src, dst, result = translate(' a:0 "Call "Bank"', None)
    assert "新訳" in dst.read_text()
    assert result["quote_reviews"] == 1
    dst.write_text('l_japanese:\n a:0 "再編集"')
    with pytest.raises(ValueError):
        c.accept_review(dst, c.read_review(dst), "a", source=src)
    assert "再編集" in dst.read_text()


def test_review_with_history_and_no_visible_inner_quotes(translate):
    src, dst, result = translate(' a:0 "Word"', previous='Word"')
    assert '旧訳' in dst.read_text()
    assert result["quote_reviews"] == 1


@pytest.mark.parametrize("chinese", [False, True])
def test_queue_review_requires_individual_choice(translate, monkeypatch, chinese):
    from unittest.mock import Mock
    src, dst, result = translate(' a:0 "Call "Bank"\n b:0 "Say "More"', ' a:0 "甲"\r\n b:0 "乙"\r\n', chinese)
    before = dst.read_bytes()
    item = {"input": str(src), "output": str(dst.parent.parent),
            "status": main.status_value("quote_review", count=2)}
    app = Mock()
    app._active_file_operation_names.return_value = []
    app._selected_chinese_queue_entries.return_value = [(0, item)]
    app._selected_normal_queue_entries.return_value = [(0, item)]
    ask = Mock(side_effect=[False, True, None, True])
    monkeypatch.setattr(main.messagebox, "askyesnocancel", ask)
    main.App._review_rows(app, chinese)
    assert ask.call_count == 2 and "新訳" in ask.call_args.args[1]
    assert dst.read_bytes() == before and c.read_review(dst)["rows"][0]["key"] == "a"
    main.App._review_rows(app, chinese)
    assert dst.read_bytes() == before and item["status"] == main.status_value("quote_review", count=1)
    main.App._review_rows(app, chinese)
    assert not c.read_review(dst) and item["status"] == main.status_value("done")
    assert c.parse_localization_file(dst)[1] == {"a": "新訳", "b": "新訳"}


def test_review_qa_and_diagnosis_blocked(translate):
    src, dst, result = translate(' a:0 "Call "Bank"')
    initial = dst.read_bytes()
    with pytest.raises(ValueError):
        c.qa_file_with_auto_repair(dst, src)
    with pytest.raises(ValueError):
        main.App._apply_localization_removal_plan(None, {str(dst): {"a"}})
    assert dst.read_bytes() == initial


@pytest.mark.parametrize("changed", ["mod", "source"])
def test_review_changed_inputs(translate, changed):
    src, dst, result = translate(' a:0 "Call "Bank"', mod=' a:0 "別訳"')
    (src if changed == "source" else src.parent.parent / "japanese" / dst.name).write_text("changed")
    with pytest.raises(ValueError):
        c.accept_review(dst, c.read_review(dst), "a", source=src)
    assert "旧訳" in dst.read_text()


def test_missing_close_after_whitespace(translate):
    src, dst, result = translate(' a:0 "Word" ', previous='Word" ')
    assert "旧訳" in dst.read_text()
    assert result["quote_reviews"] == 1


@pytest.mark.parametrize("old", [None, ' a:0 "旧訳"'])
def test_untracked_mod_edit_is_backed_up_on_replace(translate, old):
    src, dst, result = translate(' a:0 "Wind 7"', old=old, mod=' a:0 "旧訳"')
    assert result["quote_reviews"] == 0 and "新訳" in dst.read_text()
    mod = src.parent.parent / "japanese" / dst.name
    before = mod.read_bytes()
    main._copy_target_output(dst, mod, "japanese", set())
    assert mod.read_bytes() == dst.read_bytes()
    row, = [r for r in c.file_backups() if r["target_root"] == mod.resolve()]
    c.restore_file_backup(row)
    assert mod.read_bytes() == before
