"""I-13/I-17: traces record the provider finish_reason as observed; control flow is unchanged."""
import json

from src.llm.client import LLMResponse
from src.llm.stream import OpenAIStreamAggregator
from src.policy.budget import Budget
from src.policy.sandbox import Sandbox
from src.runtime.loop import AgentLoop, observed_finish_reason
from src.tools.registry import ToolRegistry
from src.tracing.events import EventBus
from src.tracing.models import StepRecord
from tests.fixtures.mock_llm import MockLLMClient


def _sse(obj):
    return b"data: " + json.dumps(obj).encode() + b"\n\n"


def test_done_only_stream_marks_finish_reason_defaulted():
    agg = OpenAIStreamAggregator()
    agg.feed_bytes(_sse({"choices": [{"delta": {"content": "hi"}}]}) + b"data: [DONE]\n\n")
    result = agg.finish()
    assert result.fail is None
    assert result.finish_reason == "stop"  # legacy value kept for control flow
    assert result.finish_reason_defaulted is True


def test_explicit_finish_reason_is_not_defaulted():
    agg = OpenAIStreamAggregator()
    agg.feed_bytes(_sse({"choices": [{"delta": {"content": "hi"}, "finish_reason": "length"}]})
                   + b"data: [DONE]\n\n")
    result = agg.finish()
    assert result.finish_reason == "length"
    assert result.finish_reason_defaulted is False


def test_observed_finish_reason():
    assert observed_finish_reason(LLMResponse(finish_reason="length")) == "length"
    assert observed_finish_reason(LLMResponse(finish_reason=None)) is None
    assert observed_finish_reason(LLMResponse(finish_reason="stop", finish_reason_defaulted=True)) is None


def test_step_record_serializes_finish_reason():
    assert StepRecord(step=1, phase="done", messages_snapshot=0).to_dict()["finish_reason"] is None
    assert StepRecord(step=1, phase="done", messages_snapshot=0,
                      finish_reason="stop").to_dict()["finish_reason"] == "stop"


async def test_llm_complete_event_and_step_carry_finish_reason(tmp_path):
    workspace = tmp_path / "ws"
    workspace.mkdir()
    bus = EventBus(tmp_path / "events")
    bus.open("t")
    agent = AgentLoop(
        llm=MockLLMClient([LLMResponse(text="done", finish_reason="stop", finish_reason_defaulted=True,
                                       usage={"total_tokens": 1})]),
        tools=ToolRegistry(), sandbox=Sandbox(workspace_root=workspace),
        budget=Budget(max_steps=3, total_timeout_seconds=30, step_timeout_seconds=10),
        enabled_tools=[], event_bus=bus,
    )
    result = await agent.run("say done", task_id="t")
    bus.close()
    assert result.success  # defaulted "stop" still succeeds: interception unchanged
    events = [json.loads(line) for path in (tmp_path / "events").iterdir()
              for line in path.read_text(encoding="utf-8").splitlines()]
    complete = [e for e in events if e["event"] == "llm_complete"]
    assert complete and complete[0]["finish_reason"] is None
    assert complete[0]["finish_reason_observed"] is False
    assert result.steps[-1].finish_reason is None
