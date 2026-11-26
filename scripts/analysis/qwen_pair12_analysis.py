"""Offline U/N paired analysis for the 12-task Qwen FIX-15 extension.

Reads only plan/results/run artifacts.  It never launches, waits for, or calls a
model, Docker, a grader, or the network.  The FIX-12/FIX-15 gold-reference and
failure-class rules are reused without changing their frozen thresholds.
"""
from __future__ import annotations

import argparse
import json
import math
import random
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts" / "analysis"))
import qwen_calibration as old  # noqa: E402

rules = old.strict_rules
references = old.strict_references
ARMS = ("U-new", "N")
DEFAULT_ROOT = ROOT / "runs" / "qwen37-flash-extension" / "paired"


def read_json(path: Path, default=None):
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else default


def planned_slots(root: Path) -> list[dict]:
    plan = read_json(root / "plan.json") or read_json(root.parent / "plan.json")
    if plan:
        slots = plan.get("slots") or []
        if slots:
            return [{"task": row["task"], "arm": row["arm"]} for row in slots]
    # Historical calibration predates plan.json at this location.
    return [{"task": task.name, "arm": arm}
            for task in sorted((p for p in root.iterdir() if p.is_dir()), key=lambda p: p.name)
            for arm in ARMS if (task / arm).is_dir()]


def reference_specs(tasks: set[str]) -> dict[str, dict]:
    original = references.WORK
    references.WORK = ROOT / "runs" / "fix13-prep" / "work"
    try:
        found = {task: references.task_reference(task) for task in sorted(tasks)}
    finally:
        references.WORK = original
    missing = [task for task, ref in found.items() if not ref.get("files")]
    if missing:
        raise ValueError("missing FIX-15 prepared gold references: " + ", ".join(missing))
    return found


def structural_text(run_dir: Path, events: list[dict]) -> dict:
    turns, seen = [], set()
    for event in events:
        if event.get("event_type") != "state.saved":
            continue
        response = old.payload(run_dir, event).get("response") or {}
        calls = response.get("tool_calls") or []
        if not calls:
            continue
        key = tuple(c.get("id") for c in calls if isinstance(c, dict)) or (event.get("step_id"),)
        if key in seen:
            continue
        seen.add(key)
        text = old.visible_text(response)
        request = old.step(event)
        request = request + 1 if request is not None else None
        turns.append({"request": request, "tool_calls": len(calls), "visible": bool(text),
                      "words": len(text.split()), "within_40_words": bool(text) and len(text.split()) <= 40})
    eligible = [row for row in turns if row["request"] != 1]
    return {"denominator": "subsequent tool-use turns; request 1 excluded",
            "tool_turns": len(eligible),
            "visible_turns": sum(row["visible"] for row in eligible),
            "within_40_word_turns": sum(row["within_40_words"] for row in eligible),
            "all_within_40_words": bool(eligible) and all(row["within_40_words"] for row in eligible),
            "turns": eligible}


def trajectory(run_dir: Path, reference: dict) -> dict:
    events = old.events(run_dir / "events.jsonl")
    code_files = {row["path"] for row in reference["files"] if row["code"]}
    patterns = [rules.ref_pattern(row) for row in reference["refs"]]
    results = {e.get("tool_call_id"): e for e in events if e.get("event_type") == "tool.result"}
    request_by_step, requests = {}, 0
    for event in events:
        if event.get("event_type") == "model.started":
            requests += 1
            s = old.step(event)
            if s is not None:
                request_by_step.setdefault(s, requests)
    calls = []
    for order, event in enumerate(events):
        if event.get("event_type") != "tool.intent":
            continue
        intent = old.payload(run_dir, event)
        result_event = results.get(event.get("tool_call_id")) or {}
        result = old.payload(run_dir, result_event) if result_event else {}
        args = intent.get("arguments") or {}
        output = result.get("output") if isinstance(result.get("output"), str) else None
        io = old.call_io(intent.get("name", ""), args, output, bool(result.get("success")))
        command = args.get("command") if isinstance(args.get("command"), str) else ""
        kind = old.call_kind(intent.get("name", ""), io, command)
        paths = {u.path.replace("\\", "/").lstrip("./") for u in io.units if u.kind != "search"}
        direct_file_read = any(old.path_is_reference(path, code_files) for path in paths)
        search_hit = bool(output) and any(path in output.replace("\\", "/") for path in code_files)
        file_hit = direct_file_read or search_hit
        # Frozen FIX-12 fallback: for module-level gold changes, a successful
        # line/file read of the reference code file is itself the strict read.
        strict_hit = direct_file_read and (reference["granularity"] == "file" or
                                            bool(output) and any(p.search(output) for p in patterns))
        s = old.step(event)
        request = request_by_step.get(s, s + 1 if s is not None else None)
        calls.append({"order": order, "request": request, "kind": kind,
                      "edit": kind == "edit", "file_hit": file_hit, "strict_hit": strict_hit})
    edits = [row for row in calls if row["edit"]]
    first_edit_order = min((row["order"] for row in edits), default=None)
    # Event order is authoritative. Request equality alone is ambiguous when a
    # response emits a read and an edit in the same tool batch.
    before = lambda row: first_edit_order is None or row["order"] < first_edit_order
    strict_reads = [row for row in calls if row["strict_hit"] and before(row)]
    file_reads = [row for row in calls if row["file_hit"] and before(row)]
    return {"requests": requests, "edit_calls": len(edits),
            "first_edit_request": min((row["request"] for row in edits if row["request"] is not None), default=None),
            "strict_reference_before_first_edit": bool(strict_reads),
            "strict_reference_requests": sorted({r["request"] for r in strict_reads if r["request"] is not None}),
            "file_proxy_before_first_edit": bool(file_reads),
            "file_proxy_requests": sorted({r["request"] for r in file_reads if r["request"] is not None}),
            "same_request_read_edit": any(r["request"] == e["request"] for r in calls if r["strict_hit"]
                                           for e in edits if r["request"] is not None),
            "text_structure": structural_text(run_dir, events)}


def result_index(root: Path) -> tuple[dict[tuple[str, str], dict], bool]:
    result_path = root / "results.json" if (root / "results.json").is_file() else root.parent / "results.json"
    authoritative = result_path.is_file()
    payload = read_json(result_path) or {}
    rows = payload.get("slots") or payload.get("results") or [] if isinstance(payload, dict) else payload
    return ({(row.get("task"), row.get("arm")): row for row in rows if row.get("task") and row.get("arm")},
            authoritative)


def slot(root: Path, spec: dict, reference: dict, indexed: dict | None,
         require_index: bool) -> tuple[dict | None, list[str]]:
    run_dir = root / spec["task"] / spec["arm"]
    if require_index and indexed is None:
        return None, ["absent_from_launcher_results"]
    # The per-slot launcher result is the recovery authority before the
    # aggregate results file exists.  A bare summary may be left by an
    # interrupted run and must not promote that slot to valid.
    if indexed is None:
        indexed = read_json(run_dir / "extension-result.json")
    if indexed is None and (root / "plan.json").is_file():
        return None, ["missing_extension_result"]
    # Historical six-slot calibration predates extension-result.json.
    if indexed is None:
        indexed = read_json(run_dir / "calibration-result.json") or {}
    problems = list((indexed or {}).get("problems") or [])
    summary = (indexed or {}).get("summary")
    if not isinstance(summary, dict):
        summary = read_json(run_dir / "summary.json")
    if not summary:
        return None, problems + ["missing_summary"]
    if not (run_dir / "events.jsonl").is_file():
        return None, problems + ["missing_events"]
    if problems:
        return None, problems
    trace = trajectory(run_dir, reference)
    changed = sorted(summary.get("changed_files") or [])
    ref_files = sorted(row["path"] for row in reference["files"] if row["code"])
    baseline = ROOT / "runs" / "fix13-prep" / "work" / spec["task"] / "staging" / "baseline"
    source_files = [name for name in changed
                    if not rules.is_test_path(name) and (baseline / name).is_file()]
    cls = None
    if not summary.get("solved"):
        cls = rules.edited_class(trace["edit_calls"], changed, ref_files)
        if cls is None:
            located = min(trace["strict_reference_requests"], default=None)
            cls = rules.classify(located, trace["requests"], summary.get("stop_reason"))
    located_no_edit = bool(trace["strict_reference_requests"]) and not trace["edit_calls"]
    return {"task": spec["task"], "arm": spec["arm"], "solved": bool(summary.get("solved")),
            "status": summary.get("status"), "stop_reason": summary.get("stop_reason"),
            "changed_files": changed, "source_files": source_files,
            "source_edit": bool(source_files), "any_edit_event": bool(trace["edit_calls"]),
            "located_no_edit": located_no_edit,
            "failure_class": cls,
            "reference_granularity": reference["granularity"], **trace}, []


def exact_discordant(plus: int, minus: int) -> float:
    n = plus + minus
    if not n:
        return 1.0
    tail = sum(math.comb(n, k) for k in range(min(plus, minus) + 1)) / 2 ** n
    return min(1.0, 2 * tail)


def paired(rows: list[dict], valid_tasks: list[str]) -> dict:
    by = {(r["task"], r["arm"]): r for r in rows}
    metrics = {"located_no_edit": lambda r: r["located_no_edit"],
               "solved": lambda r: r["solved"], "source_edit": lambda r: r["source_edit"],
               "no_edit": lambda r: not r["any_edit_event"],
               "found_idle": lambda r: r["failure_class"] == "found_idle"}
    out = {}
    for name, fn in metrics.items():
        diffs = [int(fn(by[(t, "N")])) - int(fn(by[(t, "U-new")])) for t in valid_tasks]
        plus, minus = diffs.count(1), diffs.count(-1)
        rng, boots = random.Random(12015 + len(name)), []
        for _ in range(20000):
            boots.append(sum(diffs[rng.randrange(len(diffs))] for _ in diffs) / len(diffs))
        boots.sort()
        out[name] = {"n_pairs": len(diffs), "N_only": plus, "U_only": minus,
                     "difference_N_minus_U": sum(diffs) / len(diffs),
                     "exact_discordant_p": exact_discordant(plus, minus),
                     "task_bootstrap_95": [boots[500], boots[19499]]}
    return out


def analyze(root: Path) -> dict:
    specs = planned_slots(root)
    expected = {(row["task"], row["arm"]) for row in specs}
    tasks = {task for task, _ in expected}
    refs, (indexed, require_index) = reference_specs(tasks), result_index(root)
    rows, invalid = [], []
    for spec in sorted(specs, key=lambda x: (x["task"], x["arm"])):
        row, problems = slot(root, spec, refs[spec["task"]],
                             indexed.get((spec["task"], spec["arm"])), require_index)
        if row:
            rows.append(row)
        else:
            invalid.append({**spec, "problems": problems})
    present = {(r["task"], r["arm"]) for r in rows}
    valid_tasks = sorted(t for t in tasks if all((t, arm) in present for arm in ARMS))
    missing = [{"task": t, "arm": a} for t, a in sorted(expected - present)]
    by_arm = {}
    for arm in ARMS:
        selected = [r for r in rows if r["arm"] == arm]
        by_arm[arm] = {"valid_slots": len(selected), "solved": sum(r["solved"] for r in selected),
                       "located_no_edit": sum(r["located_no_edit"] for r in selected),
                       "source_edit": sum(r["source_edit"] for r in selected),
                       "no_edit": sum(not r["any_edit_event"] for r in selected),
                       "failure_classes": dict(Counter(r["failure_class"] for r in selected if r["failure_class"])),
                       "text_structure": {"tool_turns": sum(r["text_structure"]["tool_turns"] for r in selected),
                         "visible_turns": sum(r["text_structure"]["visible_turns"] for r in selected),
                         "within_40_word_turns": sum(r["text_structure"]["within_40_word_turns"] for r in selected)}}
    return {"schema": "qwen37-fix15-pair12-analysis.v1", "scope": "offline descriptive paired analysis",
            "expected_slots": len(expected), "valid_slots": len(rows), "complete_pairs": len(valid_tasks),
            "missing_or_invalid_slots": missing, "invalid_details": invalid,
            "issue_level_uncertainty": {"unit": "task/issue", "complete_case_tasks": valid_tasks,
              "excluded_incomplete_tasks": sorted(tasks - set(valid_tasks)),
              "note": "paired effects and bootstrap resample issues, not tool turns or slots"},
            "summary_by_arm": by_arm, "paired_complete_case": paired(rows, valid_tasks) if valid_tasks else {},
            "slots": rows}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    report = analyze(args.root.resolve())
    text = json.dumps(report, ensure_ascii=False, indent=2) + "\n"
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(text, encoding="utf-8")
    print(text, end="")


if __name__ == "__main__":
    main()
