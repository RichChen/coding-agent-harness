"""Offline analysis for the six-slot Qwen3.7 FIX-15 calibration.

The script reads completed ``calibration-result.json`` slots only.  It never
waits for the launcher and never calls a model, Docker, or the network.  The
historical DeepSeek comparison is deliberately descriptive because it contains
only the same three development tasks (two repeats per U-new/N arm).
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from collections import defaultdict
from decimal import Decimal
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts" / "analysis" / "reread"))
from reads import call_io  # noqa: E402
from reread import call_kind  # noqa: E402

sys.path.insert(0, str(ROOT / "scripts" / "analysis" / "fix12_no_edit"))
import references as strict_references  # noqa: E402
import rules as strict_rules  # noqa: E402

DEFAULT_ROOT = ROOT / "runs" / "qwen37-flash-calibration" / "paired"
HISTORY = ROOT / "docs" / "analysis" / "fix15" / "runs.json"
ARMS = ("U-new", "N")
EDIT_TOOLS = {"write_file", "search_replace", "edit_file"}


def load(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def step(event: dict) -> int | None:
    value = (event.get("payload") or {}).get("step")
    if isinstance(value, int):
        return value
    match = re.fullmatch(r"step-(\d+)", event.get("step_id") or "")
    return int(match.group(1)) if match else None


def reference_specs() -> dict[str, dict]:
    selected = sorted({row["task"] for row in load(HISTORY)})[:3]
    manifest = yaml.safe_load((ROOT / "configs" / "rebench" / "fix13-tasks.yaml")
                              .read_text(encoding="utf-8"))["tasks"]
    found = {}
    # Reuse the original FIX-12/FIX-15 gold-hunk-to-innermost-span
    # implementation against the FIX-13-prepared copies used by FIX-15.
    original_work = strict_references.WORK
    strict_references.WORK = ROOT / "runs" / "fix13-prep" / "work"
    for row in manifest:
        if row["id"] not in selected:
            continue
        found[row["id"]] = strict_references.task_reference(row["id"])
    strict_references.WORK = original_work
    if set(found) != set(selected):
        raise ValueError("selected FIX-15 task metadata or patch_files are missing")
    return found


def events(path: Path) -> list[dict]:
    with path.open(encoding="utf-8") as stream:
        return [json.loads(line) for line in stream if line.strip()]


def payload(run_dir: Path, event: dict) -> dict:
    value = event.get("payload") or {}
    ref = value.get("artifact_ref") if isinstance(value, dict) else None
    if not ref:
        return value
    artifact = run_dir / "session" / "artifacts" / ref["path"]
    return load(artifact)


def visible_text(response: dict) -> str:
    content = response.get("text")
    if content is None:
        content = response.get("content")
    if isinstance(content, str):
        return content.strip()
    if isinstance(content, list):
        return "\n".join(part.get("text", "") for part in content
                         if isinstance(part, dict)).strip()
    return ""


def structural_n_adherence(run_dir: Path, run_events: list[dict]) -> dict:
    """Check only the observable N contract: visible <=40-word text and tools in one response.

    Whether a sentence is genuinely a next action (rather than a result summary
    or hidden reasoning) requires semantic review and is not inferred here.
    """
    turns = []
    seen = set()
    for event in run_events:
        if event["event_type"] != "state.saved":
            continue
        response = payload(run_dir, event).get("response") or {}
        calls = response.get("tool_calls") or []
        if not calls:
            continue
        ids = tuple(call.get("id") for call in calls if isinstance(call, dict))
        key = ids or (event.get("step_id"),)
        if key in seen:
            continue
        seen.add(key)
        text = visible_text(response)
        words = len(text.split())
        request = (step(event) + 1) if step(event) is not None else None
        turns.append({"request": request,
                      "tool_calls": len(calls), "visible": bool(text), "words": words,
                      "adherent": bool(text) and words <= 40})
    eligible = [turn for turn in turns if turn["request"] != 1]
    return {
        "scope": "structural visible-text/same-response check; sentence semantics not classified",
        "denominator": "subsequent tool-use turns; request 1 excluded",
        "first_tool_request_excluded": any(turn["request"] == 1 for turn in turns),
        "tool_turns": len(eligible),
        "adherent_tool_turns": sum(turn["adherent"] for turn in eligible),
        "all_tool_turns_adherent": bool(eligible) and all(turn["adherent"] for turn in eligible),
        "violations": [turn for turn in eligible if not turn["adherent"]],
    }


def path_is_reference(path: str, references: set[str]) -> bool:
    path = path.replace("\\", "/").lstrip("./")
    return any(path == ref or path.endswith("/" + ref) for ref in references)


def trajectory(run_dir: Path, reference: dict) -> dict:
    run_events = events(run_dir / "events.jsonl")
    code_files = [row["path"] for row in reference["files"] if row["code"]]
    patterns = [strict_rules.ref_pattern(row) for row in reference["refs"]]
    results = {event.get("tool_call_id"): event for event in run_events
               if event["event_type"] == "tool.result"}
    request_by_step = {}
    requests = 0
    for event in run_events:
        if event["event_type"] == "model.started":
            requests += 1
            event_step = step(event)
            if event_step is not None:
                request_by_step.setdefault(event_step, requests)

    calls = []
    for event in run_events:
        if event["event_type"] != "tool.intent":
            continue
        intent_payload = payload(run_dir, event)
        result_event = results.get(event.get("tool_call_id")) or {}
        result = payload(run_dir, result_event) if result_event else {}
        args = intent_payload.get("arguments") or {}
        output = result.get("output") if isinstance(result.get("output"), str) else None
        io = call_io(intent_payload.get("name", ""), args, output, bool(result.get("success")))
        event_step = step(event)
        request = request_by_step.get(event_step, (event_step + 1) if event_step is not None else None)
        command = args.get("command") if isinstance(args.get("command"), str) else ""
        writes = call_kind(intent_payload.get("name", ""), io, command) == "edit"
        reads_reference = any(unit.kind != "search" and path_is_reference(unit.path, set(code_files))
                              for unit in io.units)
        # A successful search is evidence of seeing a reference only when its
        # returned path names that file; searching a parent directory alone is not.
        search_reference = bool(output) and any(ref in output.replace("\\", "/") for ref in code_files)
        strict_span = reads_reference and bool(patterns) and bool(output) and any(p.search(output) for p in patterns)
        calls.append({"request": request, "writes": writes,
                      "reference_file": reads_reference or search_reference,
                      "reference_span": strict_span})
    edit_requests = [call["request"] for call in calls if call["writes"] and call["request"] is not None]
    first_edit = min(edit_requests) if edit_requests else None
    def before(key):
        return [call for call in calls if call[key] and
                (first_edit is None or (call["request"] is not None and call["request"] <= first_edit))]
    strict_before, file_before = before("reference_span"), before("reference_file")
    return {"requests": requests, "first_edit_request": first_edit,
            "strict_reference_span_before_first_edit": bool(strict_before),
            "strict_reference_span_requests": sorted({call["request"] for call in strict_before
                                                        if call["request"] is not None}),
            "file_reference_proxy_before_first_edit": bool(file_before),
            "file_reference_proxy_requests": sorted({call["request"] for call in file_before
                                                       if call["request"] is not None}),
            "n_adherence": structural_n_adherence(run_dir, run_events)}


def slot_row(path: Path, reference: dict) -> dict:
    snapshot = load(path / "calibration-result.json")
    summary = snapshot["summary"]
    trace = trajectory(path, reference)
    settlements = snapshot.get("settlements") or []
    prompt = sum(int(row.get("prompt_tokens") or 0) for row in settlements)
    completion = sum(int(row.get("completion_tokens") or 0) for row in settlements)
    cache_hit = sum(int(row.get("prompt_cache_hit_tokens") or 0) for row in settlements)
    changed = sorted(summary.get("changed_files") or [])
    references = [row["path"] for row in reference["files"] if row["code"]]
    refs = set(references)
    arm = path.name
    baseline = ROOT / "runs" / "fix13-prep" / "work" / summary["task_id"] / "staging" / "baseline"
    source_change = any(not strict_rules.is_test_path(name) and (baseline / name).is_file()
                        for name in changed)
    return {
        "task": summary["task_id"], "arm": arm, "status": summary.get("status"),
        "solved": bool(summary.get("solved")), "requests": trace["requests"],
        "summary_model_calls": summary.get("model_calls"),
        "first_edit_request": trace["first_edit_request"],
        "reference_files": references,
        "reference_granularity": reference["granularity"],
        "reference_spans": reference["refs"],
        "strict_reference_span_before_first_edit": trace["strict_reference_span_before_first_edit"],
        "strict_reference_span_requests": trace["strict_reference_span_requests"],
        "file_reference_proxy_before_first_edit": trace["file_reference_proxy_before_first_edit"],
        "file_reference_proxy_requests": trace["file_reference_proxy_requests"],
        "actual_changes": {"files": changed,
                           "reference_files": sorted(refs & set(changed)),
                           "file_count": len(changed)},
        "changed_files": changed, "changed_reference_files": sorted(refs & set(changed)),
        "source_change": source_change,
        "prompt_tokens": prompt, "prompt_cache_hit_tokens": cache_hit,
        "completion_tokens": completion, "total_tokens": prompt + completion,
        "cost_cny": str(summary.get("cost_cny")),
        "n_visible_text_tool_adherence": trace["n_adherence"] if arm == "N" else None,
        "problems": snapshot.get("problems") or [],
    }


def summarize(rows: list[dict]) -> dict:
    out = {}
    for arm in ARMS:
        selected = [row for row in rows if row["arm"] == arm]
        out[arm] = {
            "n": len(selected), "solved": sum(row["solved"] for row in selected),
            "strict_reference_span_before_first_edit": sum(row["strict_reference_span_before_first_edit"]
                                                             for row in selected),
            "file_reference_proxy_before_first_edit": sum(row["file_reference_proxy_before_first_edit"]
                                                            for row in selected),
            "source_change": sum(row["source_change"] for row in selected),
            "requests": sum(row["requests"] for row in selected),
            "total_tokens": sum(row["total_tokens"] for row in selected),
            "cost_cny": str(sum((Decimal(row["cost_cny"]) for row in selected), Decimal("0"))),
        }
    return out


def historical(selected_tasks: set[str]) -> dict:
    rows = [row for row in load(HISTORY)
            if row["task"] in selected_tasks and row["group"] in ARMS]
    by_task = defaultdict(list)
    for row in rows:
        by_task[row["task"]].append(row)
    return {
        "note": "descriptive old DeepSeek FIX-15 observations only; not an inferential or matched-model comparison",
        "n": len(rows),
        "matched_metrics": ["solved", "source_change", "requests", "cost_cny",
                            "strict_reference_span_before_first_edit"],
        "by_arm": {arm: {"n": len(a := [r for r in rows if r["group"] == arm]),
                           "solved": sum(r["solved"] for r in a),
                           "source_change": sum(bool(r.get("source_change")) for r in a),
                           "strict_reference_span_before_first_edit": sum(
                               r.get("located_request") is not None and
                               (r.get("first_edit_request") is None or
                                r["located_request"] <= r["first_edit_request"]) for r in a),
                           "requests": sum(int(r["requests"]) for r in a),
                           "cost_cny": str(sum((Decimal(str(r["cost_cny"])) for r in a), Decimal("0")))}
                   for arm in ARMS},
        "by_task": {task: {arm: {"n": len(a := [r for r in task_rows if r["group"] == arm]),
                                    "solved": sum(r["solved"] for r in a),
                                    "source_change": sum(bool(r.get("source_change")) for r in a),
                                    "strict_reference_span_before_first_edit": sum(
                                        r.get("located_request") is not None and
                                        (r.get("first_edit_request") is None or
                                         r["located_request"] <= r["first_edit_request"]) for r in a),
                                    "requests": sum(int(r["requests"]) for r in a),
                                    "cost_cny": str(sum((Decimal(str(r["cost_cny"])) for r in a),
                                                        Decimal("0")))}
                            for arm in ARMS}
                    for task, task_rows in sorted(by_task.items())},
    }


def analyze(root: Path) -> dict:
    refs = reference_specs()
    rows = []
    for task in sorted(refs):
        for arm in ARMS:
            path = root / task / arm
            if (path / "calibration-result.json").is_file():
                rows.append(slot_row(path, refs[task]))
    expected = [{"task": task, "arm": arm} for task in sorted(refs) for arm in ARMS]
    present = {(row["task"], row["arm"]) for row in rows}
    return {
        "schema": "qwen37-fix15-calibration-analysis.v1",
        "scope": "offline descriptive development calibration",
        "complete_slots": len(rows), "expected_slots": len(expected),
        "missing_slots": [slot for slot in expected if (slot["task"], slot["arm"]) not in present],
        "summary_by_arm": summarize(rows),
        "slots": sorted(rows, key=lambda row: (row["task"], row["arm"])),
        "old_deepseek_three_task_reference": historical(set(refs)),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    parser.add_argument("--output", type=Path, help="optional JSON output; stdout is always written")
    args = parser.parse_args()
    result = analyze(args.root.resolve())
    text = json.dumps(result, ensure_ascii=False, indent=2) + "\n"
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(text, encoding="utf-8")
    print(text, end="")


if __name__ == "__main__":
    main()
