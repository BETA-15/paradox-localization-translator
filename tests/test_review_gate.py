from types import SimpleNamespace

import pytest
import main


@pytest.mark.parametrize("fields", [{"failed": 1}, {"skipped": 1}])
def test_exit_keeps_unresolved_queue_and_excludes_it_from_overwrite(fields):
    actions = []
    noop = lambda *a: None
    state = SimpleNamespace(
        worker=None, _save_llm_preferences=noop, _save_translation_status_state=noop,
        _save_diagnostic_state=noop, _save_shared_mod_state_cache=noop, _save_workspace_state=noop,
        _delete_session=lambda: actions.append("delete"),
        _write_session_file=lambda **kw: actions.append(kw),
        queue_items=[{"status": main.status_value("done_unresolved", **fields)}],
    )
    state._queue_item_is_completed = lambda item: main.App._queue_item_is_completed(state, item)
    main.App._save_exit_state(state)
    assert actions == [{"active": False, "restore_on_launch": True}]
    assert not state._queue_item_is_completed(state.queue_items[0])
    assert state._queue_item_is_completed({"status": main.status_value("done")})
