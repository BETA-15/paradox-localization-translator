import pytest
import translator_core as core


@pytest.mark.parametrize("bad", ["門を開く", "@@0@@と@@0@@の門を開く", "@@0@@の門@@9@@を開く"])
def test_invalid_tokens_rejected_on_batch_retry_and_resume(tmp_path, monkeypatch, bad):
    source = tmp_path / "mod_l_english.yml"
    source.write_text('l_english:\n a:0 "Open the $COUNTRY$ gate"\n')
    replies = iter([bad, "@@0@@の門を開く"])
    monkeypatch.setattr(core, "translate_batch", lambda *a, **kw: [next(replies)])
    out = tmp_path / "out"
    result = core.run_translation(source, out, auto_qa=False)
    assert result["failed"] == 1
    assert not core.load_cache(result["cache"])
    assert not core.cache_entry_is_valid("Open the $COUNTRY$ gate", core.restore_text(bad, ["$COUNTRY$"]), "english")
    assert core.run_translation(source, out, auto_qa=False)["jobs"] == 1
    assert core.parse_localization_file(out / "japanese/mod_l_japanese.yml")[1]["a"] == "$COUNTRY$の門を開く"


@pytest.mark.parametrize("source, translated", [
    ("Give $ITEM$ to $NAME$", "$NAME$に$ITEM$を渡す"),
    ("Give [Item.GetName] to [Character.GetName]", "[Character.GetName]に[Item.GetName]を渡す"),
    ("Write @@ here", "ここに@@を書く"),
])
def test_valid_cache_does_not_require_paid_retranslation(source, translated):
    assert core.cache_entry_is_valid(source, translated, "english")
    assert not any(issue["type"] in {"syntax", "placeholder"} and issue["repairable"]
                   for issue in core.qa_entries({"k": translated}, {"k": source}, "english"))


def test_color_scope_and_counts_still_matter():
    assert not core.cache_entry_is_valid("§Y$A$§! $B$", "§Y$B$§! $A$", "english")
    assert not core.cache_entry_is_valid("Give $A$ to $B$", "$B$に$B$を渡す", "english")


@pytest.mark.parametrize("qa", [False, True])
@pytest.mark.parametrize("existing", [False, True])
def test_reordering_never_costs_more_than_one_call(tmp_path, monkeypatch, qa, existing):
    from types import SimpleNamespace
    from queue import SimpleQueue
    import main
    src = tmp_path / "s_l_english.yml"
    src.write_text('l_english:\n route:0 "From $PORT$ to $CITY$"\n')
    out = tmp_path / "out"
    target = out / "japanese/s_l_japanese.yml"
    if existing:
        target.parent.mkdir(parents=True)
        target.write_text('l_japanese:\n route:0 "前の訳"\n')
    sent = []
    def translate(*a, **kw):
        sent.append(1)
        return ["@@1@@へ@@0@@から"]
    monkeypatch.setattr(core, "translate_batch", translate)
    item = dict(input=str(src), output=str(out))
    state = SimpleNamespace(queue_items=[item], events=SimpleQueue(), controller=core.TranslationController(),
        translation_start_settings={"model":"m", "autoqa":qa}, _checkpoint=lambda *a: None,
        _ensure_item_cache=lambda item: str(tmp_path / "cache.json"), _register_cache_job=lambda item: None,
        _item_has_remaining_translation_gap=lambda item: False, _write_session_file=lambda **kw: None)
    main.App._queue_worker(state)
    assert len(sent) == 1
    assert item["status"] == main.status_value("done")
    assert core.parse_localization_file(target)[1]["route"] == "$CITY$へ$PORT$から"
