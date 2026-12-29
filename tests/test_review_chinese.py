from types import SimpleNamespace
import queue

import pytest
import main as m


@pytest.mark.parametrize("failure", ["provider", "broken", "read", "unknown", "all", "none"])
def test_chinese_worker_reports_unresolved_files_and_keys(tmp_path, monkeypatch, failure):
    source = tmp_path / "source"
    source.mkdir()
    (source / "a_l_simp_chinese.yml").write_text('l_simp_chinese:\n a:0 "打开大门"\n')
    if failure == "all":
        (source / "a_l_simp_chinese.yml").write_text("l_simp_chinese:\n broken")
    if failure in ("broken", "read", "unknown"):
        bad = source / ("generic.yml" if failure == "unknown" else "b_l_simp_chinese.yml")
        bad.write_text("l_simp_chinese:\n broken row")
        if failure in ("read", "unknown"):
            read = m.core.read_localization_text
            def read_file(path):
                if path == bad:
                    raise PermissionError("unreadable")
                return read(path)
            monkeypatch.setattr(m.core, "read_localization_text", read_file)
    def translate(*a, **kw):
        if failure == "provider":
            raise RuntimeError("offline")
        return ["門を開く"]
    monkeypatch.setattr(m.core, "translate_batch", translate)
    monkeypatch.setattr(m.threading, "Thread", lambda target, **kw: SimpleNamespace(start=target))
    noop = lambda *a, **kw: None
    widget = SimpleNamespace(config=noop, delete=noop, set=noop)
    item = dict(input=str(source), output=str(tmp_path / "out"), cache=str(tmp_path / "cache.json"))
    state = SimpleNamespace(_closing=False, chinese_worker=None, chinese_queue_items=[item],
        events=queue.Queue(), chinese_log=widget, chinese_progress={}, chinese_progress_var=widget,
        chinese_start_btn=widget, chinese_pause_btn=widget, chinese_stop_btn=widget,
        _ensure_isolated_item_output=noop, _register_cache_job=noop, _refresh_chinese_queue_tree=noop,
        _refresh_operation_states=noop, _item_has_remaining_translation_gap=lambda x: False)
    for name, value in dict(provider="Ollama", url="http://localhost", model="m", api_key="",
            preset="General", batch=1, workers=1, glossary_path="", chinese_autoqa=False,
            chinese_output=str(tmp_path / "out")).items():
        setattr(state, name + "_var", SimpleNamespace(get=lambda v=value: v))
    m.App._start_chinese_selected(state, [0], _llm_ready=True)
    events = dict(state.events.queue)
    if failure == "all":
        assert "chinese_error" in events
        assert item["status"] == m.status_value("unresolved_error")
        return
    assert "chinese_error" not in events, events.get("chinese_error")
    done = events["chinese_done"]
    assert item["status"] == m.status_value("done" if failure == "none" else "unresolved_error")
    assert done["failed"] == int(failure == "provider")
    assert done["skipped"] == int(failure in ("broken", "read", "unknown"))
    assert done["processed_files"] == int(failure == "none")


def test_done_event_warns_instead_of_announcing_success(monkeypatch):
    calls = []
    noop = lambda *a, **kw: None
    widget = SimpleNamespace(config=noop, set=noop, get=lambda: "")
    state = SimpleNamespace(_closing=False, events=queue.Queue(), chinese_queue_items=[{}],
        chinese_progress={}, chinese_progress_var=widget, chinese_output_var=widget,
        chinese_start_btn=widget, chinese_pause_btn=widget, chinese_stop_btn=widget,
        _refresh_operation_states=noop, _poll_events=noop, after=noop,
        _append_chinese_log=noop, _set_llm_idle=noop, _source_gap_notice_for_items=noop)
    monkeypatch.setattr(m.messagebox, "showinfo", lambda *a: calls.append("info"))
    monkeypatch.setattr(m.messagebox, "showwarning", lambda *a: calls.append("warning"))
    state.events.put(("chinese_done", {"failed": 1, "skipped": 0}))
    m.App._poll_events(state)
    assert calls == ["warning"]


@pytest.mark.parametrize("body, expected", [("broken row", 1), ("l_simp_chinese:\n # reserved", 0)])
def test_chinese_folder_distinguishes_damage_from_placeholder(tmp_path, monkeypatch, body, expected):
    src = tmp_path / "source/simp_chinese"
    src.mkdir(parents=True)
    (src / "a.yml").write_text('l_simp_chinese:\n a:0 "打开大门"\n')
    (src / "other.yml").write_text(body)
    monkeypatch.setattr(m.core, "translate_batch", lambda *a, **kw: ["門を開く"])
    result = m.core.run_chinese_basis_translation(src, tmp_path / "out", auto_qa=False)
    assert result["skipped"] == expected
