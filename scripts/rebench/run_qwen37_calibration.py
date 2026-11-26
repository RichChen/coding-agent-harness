"""Run the six old-development FIX-15 U/N calibration slots with Qwen3.7 Flash."""
from __future__ import annotations

import argparse
import asyncio
import json
import sys
from datetime import date
from decimal import Decimal, ROUND_CEILING
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from scripts.rebench import run_fix15  # noqa: E402
from scripts.rebench.run_unleash import settled_records  # noqa: E402
from scripts.run_swe_task import build_prompt, prerun_check, run_task  # noqa: E402
from src.harness.factory import _load_dotenv_if_present  # noqa: E402
from src.llm.client import OpenAICompatibleAdapter  # noqa: E402
from src.policy.cny_budget import A5BudgetPlan, CnyBudgetError, CnyBudgetLedger, PriceSnapshot  # noqa: E402
from src.runtime.retry import complete_billing_usage  # noqa: E402

BASE_URL = "https://cn-beijing.maas.qianwenaiapi.com/compatible-mode/v1"
MODEL = "qwen3.7-flash-2026-07-15"
MAX_INPUT = 991_808
MAX_OUTPUT = 8192
TOTAL_CAP = Decimal("20.000")
SMOKE_RESERVE = Decimal("0.010")
OUT = ROOT / "runs/qwen37-flash-calibration/paired"
HISTORY = ROOT / "docs/analysis/fix15/runs.json"
PRICE_URL = "https://platform.qianwenai.com/docs/models/qwen3-7-flash"
ARMS = ("U-new", "N")
# Each tier gives the inclusive input threshold and the miss, hit, and output prices per million.
TIERS = (
    (32_000, Decimal("0.200"), Decimal("0.040"), Decimal("0.800")),
    (256_000, Decimal("0.600"), Decimal("0.120"), Decimal("2.400")),
    (MAX_INPUT, Decimal("1.200"), Decimal("0.240"), Decimal("4.800")),
)


class QwenAdapter(OpenAICompatibleAdapter):
    def build_payload(self, **kwargs):
        payload = super().build_payload(**kwargs)
        if payload.pop("thinking", None) != {"type": "disabled"}:
            raise ValueError("calibration requires disabled thinking")
        if payload["model"] != MODEL or payload["max_tokens"] != MAX_OUTPUT:
            raise ValueError("calibration model or output limit changed")
        payload["enable_thinking"] = False
        return payload


def cny(prompt, output, miss_price, output_price, *, hit=0, hit_price=Decimal(0)):
    amount = ((prompt - hit) * miss_price + hit * hit_price + output * output_price) / 1_000_000
    return amount.quantize(Decimal("0.000001"), rounding=ROUND_CEILING)


class CalibrationLedger(CnyBudgetLedger):
    def reserve(self, *, phase, operation_id, component, prompt_tokens, max_output_tokens):
        if max_output_tokens != MAX_OUTPUT:
            raise CnyBudgetError("unexpected request output bound")
        return super().reserve(phase=phase, operation_id=operation_id, component=component,
                               prompt_tokens=MAX_INPUT, max_output_tokens=max_output_tokens)

    def estimate(self, prompt_tokens, max_output_tokens):
        return cny(prompt_tokens, max_output_tokens, self.price.prompt_cache_miss_per_million,
                   self.price.completion_per_million)

    def settle(self, reservation_id, usage=None):
        reservation = self.outstanding[reservation_id]
        if (not complete_billing_usage(usage)
                or usage["prompt_tokens"] > reservation.prompt_tokens
                or usage["completion_tokens"] > reservation.max_output_tokens):
            usage = None
        return super().settle(reservation_id, usage)

    def _provider_row(self, reservation, usage, prompt, completion):
        threshold, miss_price, hit_price, output_price = next(tier for tier in TIERS if prompt <= tier[0])
        details = usage.get("prompt_tokens_details") or {}
        cached = details.get("cached_tokens")
        has_cache_count = type(cached) is int and 0 <= cached <= prompt
        hit = cached if has_cache_count else 0
        return {
            "reservation_id": reservation.reservation_id,
            "phase": reservation.phase,
            "operation_id": reservation.operation_id,
            "component": reservation.component,
            "status": "provider_usage",
            "cost_cny": str(cny(prompt, completion, miss_price, output_price, hit=hit, hit_price=hit_price)),
            "reserved_cny": str(reservation.reserved_cny),
            "prompt_tokens": prompt,
            "completion_tokens": completion,
            "prompt_cache_hit_tokens": hit,
            "cache_count_reported": has_cache_count,
            "pricing_tier_input_max": threshold,
        }


def make_ledger(path):
    _, miss, hit, output = TIERS[-1]
    price = PriceSnapshot("Qwen AI Platform Beijing", MODEL, MODEL, "CNY",
                          hit, miss, output, PRICE_URL, date.today().isoformat(), verified=True)
    plan = A5BudgetPlan(total_cny=TOTAL_CAP, build_cny=Decimal("0.000"),
                        pilot_cny=TOTAL_CAP - SMOKE_RESERVE, reserve_cny=SMOKE_RESERVE,
                        build_calls=0, pilot_calls=600)
    return CalibrationLedger(price, plan=plan, state_path=path, settlement="provider_usage")


def selected_tasks():
    history = json.loads(HISTORY.read_text(encoding="utf-8"))
    ids = sorted({row["task"] for row in history})[:3]
    slots, manifest = run_fix15.load_slots()
    for task_id in ids:
        available = {slot["group"] for slot in slots if slot["task"] == task_id}
        if not set(ARMS) <= available:
            raise ValueError(f"missing FIX-15 U/N task slots for {task_id}")
    if len(ids) != 3:
        raise ValueError("three historical tasks are required")
    return [manifest[task_id] for task_id in ids]


def profiles():
    return {
        arm: yaml.safe_load(run_fix15.PROFILES[arm].read_text(encoding="utf-8"))
        for arm in ARMS
    }


def offline_preflight(tasks, configs):
    raw = {arm: run_fix15.flat(config) for arm, config in configs.items()}
    changes = {key for key in raw["U-new"].keys() | raw["N"].keys()
               if raw["U-new"].get(key) != raw["N"].get(key)}
    if (changes != {"runtime.tool_intervention"}
            or [configs[arm]["runtime"]["tool_intervention"] for arm in ARMS] != ["none", "next_action"]):
        raise ValueError("FIX-15 calibration requires exactly the original U/N treatment difference")
    for config in configs.values():
        if (config["llm"]["thinking"] != "disabled" or config["llm"]["max_tokens"] != MAX_OUTPUT
                or config["policy"]["command"]["docker_network"] != "none"
                or not config["retry"]["stop_on_unknown_usage"]):
            raise ValueError("FIX-15 model bounds, network isolation or billing stop changed")
    checks = {}
    for task in tasks:
        _, image, clean, failure = prerun_check(task, mock=False)
        if not clean or failure:
            raise ValueError(f"{task['id']}: {failure or 'clean image required'}")
        build_prompt(task)
        checks[task["id"]] = image
    return checks


def save(path, value):
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2, default=str) + "\n", encoding="utf-8")
    temporary.replace(path)


def run_problems(directory, summary, settlements, rejected):
    if rejected or any(row["status"] != "provider_usage" for row in settlements):
        return ["budget admission stopped or provider usage could not be settled"]
    if (summary["status"] in {"infra_error", "delta_lost"} or summary.get("run_error")
            or summary["answer_isolation_pass"] is not True):
        return ["isolated agent phase or independent grading failed"]
    records = settled_records(directory)
    if not records or len(records) != len(settlements) or summary["model_calls"] != len(records):
        return ["model records, ledger settlements, and summary request count differ"]
    problems = []
    for index, record in enumerate(records, 1):
        request = (record.get("telemetry") or {}).get("request") or {}
        meta = record.get("provider_metadata") or {}
        usage = record.get("usage") or {}
        reasoning = (usage.get("completion_tokens_details") or {}).get("reasoning_tokens")
        if (request.get("model") != MODEL or request.get("max_tokens") != MAX_OUTPUT
                or request.get("enable_thinking") is not False
                or meta.get("response_model") != MODEL or reasoning):
            problems.append(f"request {index} violated the Qwen model or thinking contract")
    return problems


async def execute(tasks, configs, checks):
    key = _load_dotenv_if_present(ROOT / ".env").get("DASHSCOPE_API_KEY")
    if not key:
        raise ValueError("DASHSCOPE_API_KEY is required in the project .env")
    OUT.mkdir(parents=True, exist_ok=False)
    ledger = make_ledger(OUT / "cny-ledger.json")
    ledger.persist()
    plan = {
        "model": MODEL, "base_url": BASE_URL, "enable_thinking": False,
        "cap_cny": TOTAL_CAP, "prior_smoke_reserve_cny": SMOKE_RESERVE,
        "price": ledger.price.to_dict(), "tiers": TIERS, "image_checks": checks,
        "slots": [{"task": task["id"], "arm": arm} for task in tasks for arm in ARMS],
    }
    save(OUT / "plan.json", plan)
    profile_paths = {}
    for arm, config in configs.items():
        config["llm"].update(base_url=BASE_URL, model=MODEL, api_key="injected-by-launcher", trust_env=False)
        profile = OUT / f"qwen37-{arm.lower()}.yaml"
        profile.write_text(yaml.safe_dump(config, sort_keys=False), encoding="utf-8")
        profile_paths[arm] = profile

    def bind_client(agent):
        agent.llm.api_key = key
        agent.llm.adapter = QwenAdapter(BASE_URL)

    results = []
    for task in tasks:
        for arm in ARMS:
            directory = OUT / task["id"] / arm
            start = len(ledger.settlements)
            rejections = len(ledger.rejections)
            print(f"Starting {task['id']} {arm}", flush=True)
            summary = await run_task(task, profile_paths[arm], directory, mock=False,
                                     variant=f"QWEN37-{arm.upper()}", on_agent=bind_client, cny_ledger=ledger)
            settlements = ledger.settlements[start:]
            snapshot = {
                "summary": summary, "settlements": settlements, "batch_committed_cny": ledger.cost_committed,
                "problems": run_problems(directory, summary, settlements, len(ledger.rejections) != rejections),
            }
            save(directory / "calibration-result.json", snapshot)
            results.append({"task": task["id"], "arm": arm, **snapshot})
            save(OUT / "results.json", results)
            print(f"Finished {task['id']} {arm}: {summary['status']}, "
                  f"{summary['model_calls']} requests, ¥{summary['cost_cny']}", flush=True)
            if snapshot["problems"]:
                raise SystemExit("; ".join(snapshot["problems"]))


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group(required=True)
    modes.add_argument("--preflight", action="store_true", help="verify selection, profiles and Docker images offline")
    modes.add_argument("--execute", action="store_true", help="execute the six paid calibration slots")
    args = parser.parse_args()
    tasks = selected_tasks()
    configs = profiles()
    checks = offline_preflight(tasks, configs)
    if args.preflight:
        print(json.dumps({"model_calls": 0, "images": checks, "arms": ARMS}, indent=2))
    else:
        asyncio.run(execute(tasks, configs, checks))


if __name__ == "__main__":
    main()
