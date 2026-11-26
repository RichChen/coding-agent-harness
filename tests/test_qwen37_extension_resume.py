import asyncio
from decimal import Decimal

import pytest

from scripts.rebench import run_qwen37_extension as extension


@pytest.fixture
def checkpoint(tmp_path, monkeypatch):
    calibration = extension.calibration
    output = tmp_path / "serial-recovery"
    pairs = [({"id": f"task-{index}"}, calibration.ARMS) for index in range(4)]
    configs = {arm: {"llm": {}} for arm in calibration.ARMS}
    plan = {
        "prior_calibration_cny": Decimal("1.1"),
        "prior_interrupted_cny": Decimal("0.9"),
        "cap_cny": calibration.TOTAL_CAP,
        "price": calibration.make_ledger(None).price.to_dict(),
        "slots": [{"task": task["id"], "arm": arm} for task, arms in pairs for arm in arms],
    }
    calls = []
    sentinel = output / "task-3"

    async def fake_task(task, profile, directory, *, variant, cny_ledger, **kwargs):
        calls.append((task["id"], variant))
        reservation = cny_ledger.reserve(
            phase="pilot", operation_id="request", component="agent",
            prompt_tokens=100, max_output_tokens=calibration.MAX_OUTPUT,
        )
        cny_ledger.settle(reservation.reservation_id, {"prompt_tokens": 1500, "completion_tokens": 100,
                                                      "total_tokens": 1600, "provenance": "provider"})
        summary = {"task_id": task["id"], "variant": variant, "status": "failed",
                   "cost_cny": str(cny_ledger.cost_committed)}
        calibration.save(directory / "summary.json", summary)
        if len(calls) == 6:
            sentinel.write_text("intentional pair boundary", encoding="utf-8")
        return summary

    monkeypatch.setattr(calibration, "_load_dotenv_if_present", lambda path: {"DASHSCOPE_API_KEY": "fake"})
    monkeypatch.setattr(calibration, "run_task", fake_task)
    monkeypatch.setattr(calibration, "run_problems", lambda *args: [])
    with pytest.raises(SystemExit, match="task-3/U-new: could not record run evidence"):
        asyncio.run(extension.execute(pairs, configs, plan, 1, output))
    return output, pairs, configs, plan, calls, sentinel


def test_resume_runs_only_pending_slots_and_keeps_cumulative_cost(checkpoint):
    output, pairs, configs, plan, calls, sentinel = checkpoint
    with pytest.raises(ValueError, match="boundary sentinel"):
        extension.resume_state(output, plan, configs)
    sentinel.unlink()
    preserved = {path: path.read_bytes() for path in [
        output / "plan.json", output / "qwen37-n.yaml", *output.glob("*/*/extension-result.json"),
        *output.glob("*/*/cny-ledger.json"),
    ]}
    with extension.exclusive_resume(output):
        with pytest.raises(ValueError, match="resume lock"):
            with extension.exclusive_resume(output):
                pytest.fail("second launcher acquired the resume lock")
        resumed = extension.resume_state(output, plan, configs)
        assert len(resumed[0]) == 6
        asyncio.run(extension.execute(pairs[3:], configs, plan, 1, output, resumed=resumed))

    assert calls == [(slot["task"], f"QWEN37-{slot['arm'].upper()}") for slot in plan["slots"]]
    assert all(path.read_bytes() == content for path, content in preserved.items())
    all_results, cost, _ = extension.resume_state(output, plan, configs)
    assert len(all_results) == 8
    batch = extension.read_json(output / "batch-result.json")
    assert batch["attempted_slots"] == 8
    assert Decimal(batch["cumulative_committed_cny"]) == Decimal("2.0") + extension.calibration.SMOKE_RESERVE + cost


@pytest.mark.parametrize("damage", ["pending directory", "outstanding reservation", "frozen order"])
def test_resume_rejects_unreconciled_state(checkpoint, damage):
    output, _, configs, plan, _, sentinel = checkpoint
    sentinel.unlink()
    if damage == "pending directory":
        (sentinel / "U-new").mkdir(parents=True)
    elif damage == "outstanding reservation":
        path = output / "task-0" / "U-new" / "cny-ledger.json"
        record = extension.read_json(path)
        record["outstanding"] = 1
        extension.calibration.save(path, record)
    else:
        plan["slots"].reverse()
    with pytest.raises(ValueError):
        extension.resume_state(output, plan, configs)
