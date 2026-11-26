"""I-22: RunSession.append folds only the new event; state must equal a full refresh."""
import copy
import time

from src.runtime.session import RunSession
from src.tracing.store import StoreError
from tests.fixtures.recovery_worker import expected


def _drive(session):
    session.append("plugin.state", {"name": "a", "state": {"n": 1}})
    session.save_loop({"messages": [{"role": "user", "content": "x" * 20_000}], "step_number": 1})
    session.append("tool.intent", {"name": "bash", "side_effect": "write"},
                   operation_id="op1", attempt_id="a1", tool_call_id="c1")
    session.append("tool.result", {"call_id": "c1", "output": "ok", "error": "boom"},
                   operation_id="op1", attempt_id="a1", tool_call_id="c1")
    session.append("plugin.state", {"name": "a", "state": {"n": 2}})


def test_incremental_state_equals_full_refresh(tmp_path):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    with RunSession.create(tmp_path / "run", task_id="t", expected=expected(workspace)) as session:
        _drive(session)
        incremental = session.state
        assert incremental.last_seq == 6
        assert incremental.messages[-1]["content"] == "ok\nError: boom"
        assert incremental == session.refresh()


def test_failed_fold_leaves_previous_state(tmp_path):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    with RunSession.create(tmp_path / "run", task_id="t", expected=expected(workspace)) as session:
        session.append("plugin.state", {"name": "a", "state": {}})
        before = copy.deepcopy(session.refresh())
        try:
            session.append("not.a.kind", {})
        except StoreError:
            pass
        else:
            raise AssertionError("unsupported event accepted")
        assert session.state == before


def test_append_cost_does_not_grow_with_journal(tmp_path):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    with RunSession.create(tmp_path / "run", task_id="t", expected=expected(workspace)) as session:
        def batch():
            started = time.perf_counter()
            for i in range(50):
                session.append("plugin.state", {"name": "a", "state": {"i": i}})
            return time.perf_counter() - started
        early = batch()
        for _ in range(8):
            batch()
        late = batch()
        # Full re-reduce made the 450th..500th appends ~10x slower than the first 50.
        assert late < early * 4 + 0.05
