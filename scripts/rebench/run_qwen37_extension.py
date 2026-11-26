"""Run 12 new paired development tasks from the historical FIX-15 sample."""
from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import sys
from contextlib import contextmanager
from dataclasses import replace
from decimal import Decimal
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from scripts.rebench import run_qwen37_calibration as calibration  # noqa: E402
from scripts.run_swe_task import HOLDOUT, export_rule  # noqa: E402

OUT = ROOT / "runs/qwen37-flash-extension/paired"
RESUME_LOCK = ".resume.lock"
SEED = "qwen12-v1:"
PAIR_COUNT = 12
RUN_CALL_CAP = 100


def selected_pairs():
    history = json.loads(calibration.HISTORY.read_text(encoding="utf-8"))
    historical_ids = {row["task"] for row in history}
    calibration_ids = {task["id"] for task in calibration.selected_tasks()}
    eligible = historical_ids - calibration_ids
    slots, manifest = calibration.run_fix15.load_slots()
    available = {(slot["task"], slot["group"]) for slot in slots}
    if len(eligible) != 27 or any((task, arm) not in available for task in eligible for arm in calibration.ARMS):
        raise ValueError("expected 27 eligible historical FIX-15 tasks with both arms")
    ranked = sorted(eligible, key=lambda task: (hashlib.sha256((SEED + task).encode()).digest(), task))
    selected = ranked[:PAIR_COUNT]
    if set(selected) & HOLDOUT:
        raise ValueError("extension selection intersects the hold-out")
    pairs = [(manifest[task], calibration.ARMS if index % 2 == 0 else calibration.ARMS[::-1])
             for index, task in enumerate(selected)]
    return pairs, calibration_ids


def prior_spend(calibration_ids):
    prior_plan = json.loads((calibration.OUT / "plan.json").read_text(encoding="utf-8"))
    expected_slots = {(task, arm) for task in calibration_ids for arm in calibration.ARMS}
    prior_slots = [(row["task"], row["arm"]) for row in prior_plan["slots"]]
    if len(prior_slots) != len(expected_slots) or set(prior_slots) != expected_slots:
        raise ValueError("calibration plan does not match the excluded pairs")
    if any(prior_plan[field] != expected for field, expected in {
        "model": calibration.MODEL, "base_url": calibration.BASE_URL, "enable_thinking": False,
        "cap_cny": str(calibration.TOTAL_CAP), "prior_smoke_reserve_cny": str(calibration.SMOKE_RESERVE),
        "tiers": [[tier[0], *map(str, tier[1:])] for tier in calibration.TIERS],
    }.items()):
        raise ValueError("calibration plan changed model, pricing or budget")
    ledger_path = calibration.OUT / "cny-ledger.json"
    ledger_bytes = ledger_path.read_bytes()
    ledger = json.loads(ledger_bytes)
    rows = ledger["settlements"]
    total = Decimal(ledger["cost_committed"])
    historical_price = dict(prior_plan["price"])
    historical_price_hash = hashlib.sha256(json.dumps(
        historical_price, sort_keys=True, separators=(",", ":"),
    ).encode()).hexdigest()
    current_price = calibration.make_ledger(None).price.to_dict()
    if (ledger["schema"] != "a5.cny.ledger.v1" or ledger["currency"] != "CNY"
            or ledger["price_binding_hash"] != historical_price_hash
            or dict(current_price, retrieved_on=historical_price["retrieved_on"]) != historical_price
            or ledger["outstanding"] or ledger.get("rejections") or not rows or ledger["calls_started"] != len(rows)
            or any(row["status"] != "provider_usage" for row in rows)
            or total != sum(Decimal(row["cost_cny"]) for row in rows)
            or not 0 < total < calibration.TOTAL_CAP - calibration.SMOKE_RESERVE):
        raise ValueError("calibration ledger does not reconcile to provider-settled usage")
    return total, hashlib.sha256(ledger_bytes).hexdigest()


class ExtensionBudget:
    """Own all slot ledgers in one event loop. The reserve path never yields."""

    def __init__(self, prior_cost, price=None):
        self.prior_cost = prior_cost
        self.price = price
        self.ledgers = []
        self.stop_reason = None

    @property
    def committed(self):
        return self.prior_cost + calibration.SMOKE_RESERVE + sum(ledger.cost_committed for ledger in self.ledgers)

    def stop(self, reason):
        if self.stop_reason is None:
            self.stop_reason = reason
        return self.stop_reason

    def new_ledger(self, path, slot):
        template = calibration.make_ledger(None)
        plan = calibration.A5BudgetPlan(total_cny=calibration.TOTAL_CAP, build_cny=Decimal(0),
                                       pilot_cny=calibration.TOTAL_CAP - calibration.SMOKE_RESERVE,
                                       reserve_cny=calibration.SMOKE_RESERVE, build_calls=0, pilot_calls=RUN_CALL_CAP)
        ledger = SlotLedger(self.price or template.price, plan=plan, state_path=path, settlement=template.settlement)
        ledger.batch = self
        ledger.slot = slot
        ledger.persist()
        self.ledgers.append(ledger)
        return ledger


class SlotLedger(calibration.CalibrationLedger):
    def reserve(self, *, phase, operation_id, component, prompt_tokens, max_output_tokens):
        amount = self.estimate(calibration.MAX_INPUT, max_output_tokens)
        if self.batch.stop_reason or self.batch.committed + amount > calibration.TOTAL_CAP:
            reason = self.batch.stop(f"{self.slot}: cumulative CNY hard cap would be exceeded")
            self.rejections.append({"phase": phase, "operation_id": operation_id, "component": component,
                                    "reserve_cny": str(amount), "committed_cny": str(self.batch.committed),
                                    "reason": reason})
            self.persist()
            raise calibration.CnyBudgetError(reason, reason="extension_admission_stopped")
        if self.calls_started >= RUN_CALL_CAP:
            self.batch.stop(f"{self.slot}: slot attempted to exceed {RUN_CALL_CAP} requests")
            raise calibration.CnyBudgetError("slot request limit reached", reason="cny_call_cap")
        try:
            return super().reserve(phase=phase, operation_id=operation_id, component=component,
                                   prompt_tokens=prompt_tokens, max_output_tokens=max_output_tokens)
        except Exception:
            self.batch.stop(f"{self.slot}: could not reserve request budget")
            raise

    def settle(self, reservation_id, usage=None):
        try:
            row = super().settle(reservation_id, usage)
        except Exception:
            self.batch.stop(f"{self.slot}: could not settle request budget")
            raise
        if row["status"] != "provider_usage":
            reason = self.batch.stop(f"{self.slot}: complete in-bounds provider usage unavailable")
            # RetryPolicy already stops and records raw usage failures when it passes None.
            if usage is not None:
                raise calibration.CnyBudgetError(reason, reason="billing_usage_unknown")
        return row


def preflight(pairs, configs, calibration_ids, workers):
    if any(config["runtime"]["budget"]["max_model_calls"] != RUN_CALL_CAP for config in configs.values()):
        raise ValueError("FIX-15 per-run request cap changed")
    tasks = [task for task, _ in pairs]
    for task in tasks:
        for config in configs.values():
            export_rule(config, task)
    prior_cost, digest = prior_spend(calibration_ids)
    checks = calibration.offline_preflight(tasks, configs)
    return {
        "schema": "qwen37-fix15-extension-plan.v1", "model": calibration.MODEL,
        "base_url": calibration.BASE_URL, "enable_thinking": False,
        "seed": SEED, "calibration_exclusions": sorted(calibration_ids),
        "cap_cny": calibration.TOTAL_CAP, "prior_calibration_cny": prior_cost,
        "prior_calibration_ledger_sha256": digest, "prior_smoke_reserve_cny": calibration.SMOKE_RESERVE,
        "extension_available_cny": calibration.TOTAL_CAP - prior_cost - calibration.SMOKE_RESERVE,
        "per_run_request_cap": RUN_CALL_CAP, "parallel_pairs": workers,
        "price": calibration.make_ledger(None).price.to_dict(), "tiers": calibration.TIERS,
        "image_checks": checks, "slots": [{"task": task["id"], "arm": arm} for task, arms in pairs for arm in arms],
    }


def launcher_profile(config):
    return {**config, "llm": {**config["llm"], "base_url": calibration.BASE_URL,
                             "model": calibration.MODEL, "api_key": "injected-by-launcher", "trust_env": False}}


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def reconciled_slot_cost(ledger, price_hash, *, interrupted=False):
    settlements = ledger["settlements"]
    total = Decimal(ledger["cost_committed"])
    calls = ledger["calls_started"]
    if (ledger["schema"] != "a5.cny.ledger.v1" or ledger["currency"] != "CNY"
            or ledger["price_binding_hash"] != price_hash or ledger["outstanding"]
            or (not interrupted and ledger.get("rejections"))
            or type(calls) is not int or not 0 <= calls <= RUN_CALL_CAP
            or calls != len(settlements) or not total.is_finite()
            or {row["reservation_id"] for row in settlements} != set(range(1, calls + 1))
            or ledger["phase_calls"] != {"build": 0, "pilot": calls}
            or Decimal(ledger["phase_cost"]["build"]) != 0
            or Decimal(ledger["phase_cost"]["pilot"]) != total
            or any(row["status"] != "provider_usage"
                   and (not interrupted or row["status"] != "unknown_keeps_reserve")
                   for row in settlements)
            or any(not Decimal(row["cost_cny"]).is_finite() or Decimal(row["cost_cny"]) < 0
                   for row in settlements)
            or total != sum(Decimal(row["cost_cny"]) for row in settlements)):
        raise ValueError("CNY ledger does not reconcile to the recorded settlements")
    return total


def verified_slot_cost(output, slot, result, started_at, price_hash):
    task, arm = slot["task"], slot["arm"]
    name = f"{task}/{arm}"
    directory = output / task / arm
    ledger = read_json(directory / "cny-ledger.json")
    summary = read_json(directory / "summary.json")
    settlements = ledger["settlements"]
    try:
        total = reconciled_slot_cost(ledger, price_hash)
    except ValueError as error:
        raise ValueError(f"{name}: {error}") from error
    if (result != read_json(directory / "extension-result.json")
            or any(directory.glob("*.json.tmp"))
            or result["summary"] != summary or result["settlements"] != settlements or result["problems"]
            or summary["task_id"] != task or summary["variant"] != f"QWEN37-{arm.upper()}"
            or Decimal(summary["cost_cny"]) != total or summary.get("stop_reason") == "response_incomplete"
            or Decimal(result["batch_committed_cny"]) != started_at + total
            or calibration.run_problems(directory, summary, settlements, ledger.get("rejections", []))):
        raise ValueError(f"{name}: saved run evidence does not reconcile to the completed prefix")
    return total


def resume_state(output, plan, configs):
    if any(output.glob("*.json.tmp")):
        raise ValueError("serial recovery contains an unfinished checkpoint write")
    saved_plan = read_json(output / "plan.json")
    current_plan = json.loads(json.dumps(plan, default=str))
    current_plan["price"]["retrieved_on"] = saved_plan["price"]["retrieved_on"]
    if saved_plan != current_plan:
        raise ValueError("saved serial recovery plan differs from current preflight")
    price = replace(calibration.make_ledger(None).price, retrieved_on=saved_plan["price"]["retrieved_on"])
    for arm, config in configs.items():
        profile = output / f"qwen37-{arm.lower()}.yaml"
        if yaml.safe_load(profile.read_text(encoding="utf-8")) != launcher_profile(config):
            raise ValueError(f"{arm}: saved serial recovery profile differs from current preflight")

    results = read_json(output / "results.json")
    checkpoint = read_json(output / "batch-result.json")
    slots = saved_plan["slots"]
    completed = len(results)
    if ([{"task": row["task"], "arm": row["arm"]} for row in results] != slots[:completed]
            or completed % 2 or not 6 <= completed <= len(slots)
            or checkpoint["planned_slots"] != len(slots)
            or checkpoint["attempted_slots"] != completed or checkpoint["valid_slots"] != completed):
        raise ValueError("serial recovery must end with a verifiable prefix of at least three complete pairs")
    if completed < len(slots):
        next_slot = slots[completed]
        task, arm = next_slot["task"], next_slot["arm"]
        sentinel_stops = {f"{task}/{arm}: could not record run evidence ({error})"
                          for error in ("FileExistsError", "FileNotFoundError", "NotADirectoryError")}
        if checkpoint["stop_reason"] not in sentinel_stops:
            raise ValueError("serial recovery checkpoint does not record the planned boundary stop")
    elif checkpoint["stop_reason"] is not None:
        raise ValueError("complete serial recovery checkpoint records a stop failure")

    completed_arms = {}
    for slot in slots[:completed]:
        completed_arms.setdefault(slot["task"], set()).add(slot["arm"])
    for task in {slot["task"] for slot in slots}:
        directory = output / task
        arms = completed_arms.get(task)
        if arms:
            if not directory.is_dir() or {entry.name for entry in directory.iterdir()} != arms:
                raise ValueError(f"{task}: saved slot directories differ from the recorded prefix")
        elif directory.exists() or directory.is_symlink():
            raise ValueError(f"{task}: unexpected pending task path or boundary sentinel")
    known_tasks = {slot["task"] for slot in slots}
    for directory in output.iterdir():
        if directory.name not in known_tasks and directory.is_dir():
            raise ValueError(f"{directory.name}: unexpected task evidence")

    base = plan["prior_calibration_cny"] + plan["prior_interrupted_cny"] + calibration.SMOKE_RESERVE
    committed = base
    for slot, result in zip(slots, results):
        committed += verified_slot_cost(output, slot, result, committed, price.binding_hash)
    if committed != Decimal(checkpoint["cumulative_committed_cny"]) or committed > plan["cap_cny"]:
        raise ValueError("serial recovery checkpoint CNY total does not reconcile to the slot ledgers")
    return results, committed - base, price


@contextmanager
def exclusive_resume(output):
    lock = output / RESUME_LOCK
    try:
        with lock.open("x"):
            pass
    except FileExistsError as error:
        raise ValueError("a serial recovery resume lock already exists") from error
    try:
        yield
    finally:
        lock.unlink()


async def execute(pairs, configs, plan, workers, output=OUT, *, resumed=None):
    key = calibration._load_dotenv_if_present(ROOT / ".env").get("DASHSCOPE_API_KEY")
    if not key:
        raise ValueError("DASHSCOPE_API_KEY is required in the project .env")
    profile_paths = {arm: output / f"qwen37-{arm.lower()}.yaml" for arm in configs}
    if resumed is None:
        output.mkdir(parents=True, exist_ok=False)
        calibration.save(output / "plan.json", plan)
        for arm, profile in profile_paths.items():
            profile.write_text(yaml.safe_dump(launcher_profile(configs[arm]), sort_keys=False), encoding="utf-8")
    prior_results, prior_extension_cost, price = resumed or ([], Decimal(0), None)

    def bind_client(agent):
        agent.llm.api_key = key
        agent.llm.adapter = calibration.QwenAdapter(calibration.BASE_URL)

    batch = ExtensionBudget(plan["prior_calibration_cny"] + plan.get("prior_interrupted_cny", Decimal(0))
                            + prior_extension_cost, price)
    pending = iter(pairs)
    results = {(row["task"], row["arm"]): row for row in prior_results}
    order = [(row["task"], row["arm"]) for row in plan["slots"]]

    async def run_slot(task, arm):
        slot = (task["id"], arm)
        directory = output / task["id"] / arm
        directory.mkdir(parents=True, exist_ok=False)
        ledger = batch.new_ledger(directory / "cny-ledger.json", "/".join(slot))
        summary = None
        print(f"Starting {' '.join(slot)}", flush=True)
        try:
            summary = await calibration.run_task(task, profile_paths[arm], directory, mock=False,
                                                 variant=f"QWEN37-{arm.upper()}", on_agent=bind_client,
                                                 cny_ledger=ledger)
            problems = calibration.run_problems(directory, summary, ledger.settlements, ledger.rejections)
            if ledger.outstanding or ledger.calls_started > RUN_CALL_CAP:
                problems.append("unsettled reservations or excess requests")
            if summary.get("stop_reason") == "response_incomplete":
                problems.append("provider response incomplete")
        except Exception as error:
            problems = [f"run raised {type(error).__name__}"]
        if problems:
            batch.stop(f"{'/'.join(slot)}: {problems[0]}")
        result = {"task": task["id"], "arm": arm, "summary": summary, "settlements": ledger.settlements,
                  "problems": problems, "batch_committed_cny": batch.committed}
        calibration.save(directory / "extension-result.json", result)
        results[slot] = result
        calibration.save(output / "results.json", [results[slot] for slot in order if slot in results])
        status = summary["status"] if summary else "error"
        print(f"Finished {' '.join(slot)}: {status}, {ledger.calls_started} requests, "
              f"CNY {ledger.cost_committed}" + (f" ({'; '.join(problems)})" if problems else ""), flush=True)

    async def worker():
        while not batch.stop_reason:
            pair = next(pending, None)
            if pair is None:
                return
            task, arms = pair
            for arm in arms:
                if batch.stop_reason:
                    return
                try:
                    await run_slot(task, arm)
                except Exception as error:
                    batch.stop(f"{task['id']}/{arm}: could not record run evidence ({type(error).__name__})")
                    return

    await asyncio.gather(*(worker() for _ in range(workers)))
    calibration.save(output / "batch-result.json", {
        "stop_reason": batch.stop_reason, "planned_slots": len(order), "attempted_slots": len(results),
        "valid_slots": sum(not result["problems"] for result in results.values()),
        "cumulative_committed_cny": batch.committed,
    })
    if batch.stop_reason:
        raise SystemExit(batch.stop_reason)


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group(required=True)
    modes.add_argument("--preflight", action="store_true", help="check all selected tasks and the budget offline")
    modes.add_argument("--execute", action="store_true", help="run the paid extension after full preflight")
    parser.add_argument("--workers", type=int, choices=(1, 2, 3), default=3, help="concurrent task pairs")
    recovery = parser.add_mutually_exclusive_group()
    recovery.add_argument("--recover-first-interruption", action="store_true",
                          help="retain the interrupted batch charge and use a fresh serial destination")
    recovery.add_argument("--resume-serial-recovery", action="store_true",
                          help="continue the verified completed-pair prefix in the existing serial destination")
    args = parser.parse_args()
    if (args.recover_first_interruption or args.resume_serial_recovery) and args.workers != 1:
        parser.error("recovery requires --workers 1")
    pairs, calibration_ids = selected_pairs()
    configs = calibration.profiles()
    plan = preflight(pairs, configs, calibration_ids, args.workers)
    output = OUT
    if args.recover_first_interruption or args.resume_serial_recovery:
        previous = read_json(OUT / "batch-result.json")
        original = read_json(OUT / "plan.json")
        ledger_paths = list(OUT.glob("*/*/cny-ledger.json"))
        receipts = [read_json(path) for path in ledger_paths]
        if (previous["valid_slots"] or original["slots"] != plan["slots"]
                or len(receipts) != previous["attempted_slots"] or any(r["outstanding"] for r in receipts)):
            raise ValueError("interrupted batch cannot be reconciled for full serial recovery")
        if args.resume_serial_recovery:
            original_price = replace(calibration.make_ledger(None).price,
                                     retrieved_on=original["price"]["retrieved_on"])
            if (original["price"] != original_price.to_dict() or list(OUT.glob("*/*/cny-ledger.json.tmp"))
                    or {(path.parent.parent.name, path.parent.name) for path in ledger_paths} != {
                        (row["task"], row["arm"]) for row in read_json(OUT / "results.json")
                    }):
                raise ValueError("interrupted batch has unmatched spend evidence")
            charge = sum(reconciled_slot_cost(receipt, original_price.binding_hash, interrupted=True)
                         for receipt in receipts)
        else:
            charge = sum(Decimal(r["cost_committed"]) for r in receipts)
        cumulative = charge + plan["prior_calibration_cny"] + calibration.SMOKE_RESERVE
        if cumulative != Decimal(previous["cumulative_committed_cny"]):
            raise ValueError("previous cumulative spend differs from receipts")
        plan["prior_interrupted_cny"] = charge
        plan["extension_available_cny"] -= charge
        output = OUT.parent / "serial-recovery"
    if args.resume_serial_recovery:
        if args.preflight:
            if (output / RESUME_LOCK).exists():
                raise ValueError("a serial recovery resume lock already exists")
            results, cost, _ = resume_state(output, plan, configs)
            remaining = plan["extension_available_cny"] - cost
            print(json.dumps({
                "model_calls": 0, "output": str(output), "completed_slots": len(results),
                "completed_extension_cny": cost, "cumulative_committed_cny": plan["cap_cny"] - remaining,
                "remaining_cny": remaining,
                "pending_slots": plan["slots"][len(results):],
            }, indent=2, default=str))
        else:
            with exclusive_resume(output):
                resumed = resume_state(output, plan, configs)
                completed = len(resumed[0])
                if completed == len(plan["slots"]):
                    print("Serial recovery is already complete.", flush=True)
                    return
                asyncio.run(execute(pairs[completed // 2:], configs, plan, args.workers, output, resumed=resumed))
        return
    if args.preflight:
        print(json.dumps({"model_calls": 0, **plan}, indent=2, default=str))
    else:
        asyncio.run(execute(pairs, configs, plan, args.workers, output))


if __name__ == "__main__":
    main()
