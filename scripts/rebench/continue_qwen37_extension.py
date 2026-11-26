"""Continue the Qwen 12-task extension after infrastructure-invalid slots.

The frozen serial-recovery runner cannot pass a problem-bearing prefix, so this entry
point re-verifies every saved segment, then runs only still-intact frozen pairs in a
fresh destination. Pairs whose arm hit a container-cleanup failure are single-listed as
infrastructure gaps and skipped; their evidence is never rewritten.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import sys
from dataclasses import replace
from decimal import Decimal
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from scripts.rebench import run_qwen37_calibration as calibration  # noqa: E402
from scripts.rebench import run_qwen37_extension as extension  # noqa: E402

BASE = ROOT / "runs/qwen37-flash-extension"
SEGMENTS = (("serial-recovery", extension.RESUME_LOCK), ("serial-continuation", ".continue.lock"))
DESTINATION = BASE / "serial-continuation-tox"
LOCK = ".continue.lock"
INFRA_PROBLEM = "isolated agent phase or independent grading failed"


def load(path):
    return json.loads(path.read_text(encoding="utf-8"))


def prior_interruption_charge(plan):
    """Re-derive the interrupted-batch charge exactly as the frozen recovery entry does."""
    previous = load(extension.OUT / "batch-result.json")
    original = load(extension.OUT / "plan.json")
    ledger_paths = list(extension.OUT.glob("*/*/cny-ledger.json"))
    receipts = [load(path) for path in ledger_paths]
    if (previous["valid_slots"] or original["slots"] != plan["slots"]
            or len(receipts) != previous["attempted_slots"] or any(r["outstanding"] for r in receipts)):
        raise ValueError("interrupted batch cannot be reconciled for continuation")
    original_price = replace(calibration.make_ledger(None).price,
                             retrieved_on=original["price"]["retrieved_on"])
    if (original["price"] != original_price.to_dict()
            or list(extension.OUT.glob("*/*/cny-ledger.json.tmp"))
            or {(path.parent.parent.name, path.parent.name) for path in ledger_paths} != {
                (row["task"], row["arm"]) for row in load(extension.OUT / "results.json")}):
        raise ValueError("interrupted batch has unmatched spend evidence")
    charge = sum((extension.reconciled_slot_cost(receipt, original_price.binding_hash, interrupted=True)
                  for receipt in receipts), Decimal(0))
    if charge + plan["prior_calibration_cny"] + calibration.SMOKE_RESERVE != Decimal(
            previous["cumulative_committed_cny"]):
        raise ValueError("interrupted batch cumulative spend differs from receipts")
    return charge


def verify_infra_slot(directory, summary, result, grader, ledger, price_hash, committed_in):
    cost = extension.reconciled_slot_cost(ledger, price_hash, interrupted=True)
    if (result["problems"] != [INFRA_PROBLEM] or result["summary"] != summary
            or result["settlements"] != ledger["settlements"]
            or summary["status"] != "infra_error" or summary["stop_reason"] != "cleanup_failed"
            or summary["infra_reason"] != "container cleanup failed"
            or summary["model_calls"] != ledger["calls_started"] or not ledger["calls_started"]
            or grader != {"status": "infra_error", "solved": False}
            or Decimal(result["batch_committed_cny"]) != committed_in + cost):
        raise ValueError(f"{directory.parent.name}/{directory.name}: infra evidence does not reconcile")
    return cost


def verify_segment(name, directory, plan, configs, price, slots, committed_in):
    saved_plan = load(directory / "plan.json")
    current_plan = json.loads(json.dumps(plan, default=str))
    current_plan["price"]["retrieved_on"] = saved_plan["price"]["retrieved_on"]
    if saved_plan != current_plan:
        raise ValueError(f"{name}: saved plan differs from current preflight")
    for arm, config in configs.items():
        saved_profile = yaml.safe_load((directory / f"qwen37-{arm.lower()}.yaml").read_text(encoding="utf-8"))
        if saved_profile != extension.launcher_profile(config):
            raise ValueError(f"{name}/{arm}: saved profile differs from current preflight")
    if any(directory.glob("*.json.tmp")) or any(directory.glob("*.lock")):
        raise ValueError(f"{name}: unfinished checkpoint or active lock")

    results = load(directory / "results.json")
    checkpoint = load(directory / "batch-result.json")
    recorded = [{"task": row["task"], "arm": row["arm"]} for row in results]
    start = next((index for index, slot in enumerate(slots) if slot == recorded[0]), None)
    if not recorded or start is None or recorded != slots[start:start + len(recorded)]:
        raise ValueError(f"{name}: saved results are not a contiguous frozen prefix")
    valid = [row for row in results if not row["problems"]]
    if (checkpoint["planned_slots"] != len(slots) or checkpoint["attempted_slots"] != len(results)
            or checkpoint["valid_slots"] != len(valid)):
        raise ValueError(f"{name}: checkpoint slot counts do not match the evidence")

    committed = committed_in
    for slot, result in zip(slots[start:start + len(results)], results):
        slot_directory = directory / slot["task"] / slot["arm"]
        if result["problems"]:
            committed += verify_infra_slot(slot_directory, load(slot_directory / "summary.json"), result,
                                           load(slot_directory / "grader-result.json"),
                                           load(slot_directory / "cny-ledger.json"), price.binding_hash, committed)
        else:
            committed += extension.verified_slot_cost(directory, slot, result, committed, price.binding_hash)
    if committed != Decimal(checkpoint["cumulative_committed_cny"]):
        raise ValueError(f"{name}: checkpoint CNY total does not reconcile to the slot ledgers")

    attempted = {}
    for row in results:
        attempted.setdefault(row["task"], set()).add(row["arm"])
    known = {slot["task"] for slot in slots}
    if {entry.name for entry in directory.iterdir() if entry.is_dir()} != set(attempted):
        raise ValueError(f"{name}: unexpected task evidence beside the recorded prefix")
    for task, arms in attempted.items():
        entries = {entry.name for entry in (directory / task).iterdir() if entry.is_dir()}
        if entries != arms:
            raise ValueError(f"{name}/{task}: saved arm directories differ from the recorded prefix")
    if not set(attempted) <= known:
        raise ValueError(f"{name}: evidence for a task outside the frozen plan")
    return results, committed, start


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group(required=True)
    modes.add_argument("--preflight", action="store_true", help="re-verify every saved segment and the budget offline")
    modes.add_argument("--execute", action="store_true", help="run the remaining intact pairs after full preflight")
    args = parser.parse_args()

    pairs, calibration_ids = extension.selected_pairs()
    configs = calibration.profiles()
    plan = extension.preflight(pairs, configs, calibration_ids, 1)
    charge = prior_interruption_charge(plan)
    plan["prior_interrupted_cny"] = charge
    plan["extension_available_cny"] -= charge
    price = replace(calibration.make_ledger(None).price,
                    retrieved_on=load(BASE / SEGMENTS[0][0] / "plan.json")["price"]["retrieved_on"])
    slots = load(BASE / SEGMENTS[0][0] / "plan.json")["slots"]

    base = plan["prior_calibration_cny"] + plan["prior_interrupted_cny"] + calibration.SMOKE_RESERVE
    committed = base
    infra, valid_rows = [], {}
    for name, _ in SEGMENTS:
        results, committed, _ = verify_segment(name, BASE / name, plan, configs, price, slots, committed)
        for row in results:
            if row["problems"]:
                if row["problems"] != [INFRA_PROBLEM]:
                    raise ValueError(f"{name}/{row['task']}/{row['arm']}: unexpected problem set")
                infra.append({"slot": f"{row['task']}/{row['arm']}", "status": "infra_error",
                              "reason": "container cleanup failed", "graded": False})
            else:
                if row["arm"] in valid_rows.setdefault(row["task"], set()):
                    raise ValueError(f"{name}/{row['task']}/{row['arm']}: duplicate valid slot")
                valid_rows[row["task"]].add(row["arm"])

    infra_tasks = {entry["slot"].split("/")[0] for entry in infra}
    pending_tasks, incomplete = [], {}
    for task in dict.fromkeys(slot["task"] for slot in slots):
        if task in infra_tasks:
            if valid_rows.get(task) == set(calibration.ARMS):
                raise ValueError(f"{task}: infrastructure gap on a fully graded pair")
            continue
        arms = valid_rows.get(task)
        if arms == set(calibration.ARMS):
            continue
        if arms:
            incomplete[task] = sorted(arms)
            continue
        pending_tasks.append(task)
    if incomplete or pending_tasks != ["tox-dev__tox-3846"]:
        raise ValueError(f"remaining frozen pairs are not the expected tox pair: {pending_tasks} {incomplete}")
    remaining_pairs = [pair for pair in pairs if pair[0]["id"] in pending_tasks]
    pending = [{"task": task["id"], "arm": arm} for task, arms in remaining_pairs for arm in arms]
    if pending != slots[-2:]:
        raise ValueError("pending slots are not the last frozen pair")

    receipts = sorted(path for name, _ in SEGMENTS for path in (BASE / name).glob("*/*/cny-ledger.json"))
    ledger_total = sum((Decimal(load(path)["cost_committed"]) for path in receipts), Decimal(0))
    if base + ledger_total != committed:
        raise ValueError("segment ledgers do not sum to the carried cumulative total")
    if committed > plan["cap_cny"]:
        raise ValueError("cumulative committed CNY already exceeds the hard cap")
    remaining = plan["cap_cny"] - committed

    if args.preflight:
        print(json.dumps({
            "model_calls": 0, "output": str(DESTINATION),
            "valid_slots": sum(len(arms) for arms in valid_rows.values()),
            "infra_slots": infra, "skipped_pairs": sorted(infra_tasks),
            "prior_extension_cny": ledger_total, "cumulative_committed_cny": committed,
            "remaining_cny": remaining, "pending_slots": pending,
        }, indent=2, default=str))
        return

    if DESTINATION.exists() or DESTINATION.is_symlink():
        raise ValueError("continuation destination already exists")
    DESTINATION.mkdir(parents=True)
    calibration.save(DESTINATION / "plan.json", plan)
    for arm, config in configs.items():
        (DESTINATION / f"qwen37-{arm.lower()}.yaml").write_text(
            yaml.safe_dump(extension.launcher_profile(config), sort_keys=False), encoding="utf-8")
    calibration.save(DESTINATION / "continuation-receipt.json", {
        "schema": "qwen37-fix15-extension-continuation.v1",
        "segments": [name for name, _ in SEGMENTS],
        "valid_slots_carried": sum(len(arms) for arms in valid_rows.values()),
        "infra_slots": infra, "skipped_pairs": sorted(infra_tasks),
        "skipped_reason": "infrastructure_invalid_slot_single_listed",
        "prior_extension_cny": ledger_total, "cumulative_committed_cny_before": committed,
        "remaining_cny_before": remaining,
    })

    lock = DESTINATION / LOCK
    with lock.open("x"):
        pass
    try:
        asyncio.run(extension.execute(remaining_pairs, configs, plan, 1, DESTINATION,
                                      resumed=([], ledger_total, price)))
    finally:
        lock.unlink()


if __name__ == "__main__":
    main()
