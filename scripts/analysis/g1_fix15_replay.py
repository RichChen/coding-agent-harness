"""Offline replay of runs/fix15 under G1 structured error codes (no model, no Docker).

For every failed result of a harness file/search tool, compares the recorded error_kind with
the kind the G1 container wrappers would assign (classify_rpc_failure on the stderr section of
the recorded observation, only when the recorded kind is nonzero_exit).

Usage: .venv/Scripts/python.exe scripts/analysis/g1_fix15_replay.py [--runs runs/fix15] [--out docs/analysis/g1-fix15-replay.json]
Read-only on the runs; deterministic output (sorted keys, no timestamps).
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from src.tools.error_codes import POLICY_CODES, classify_rpc_failure  # noqa: E402
from src.tracing.artifacts import ArtifactStore  # noqa: E402
from src.tracing.store import EventStore  # noqa: E402

FILE_TOOLS = ("read_file", "write_file", "list_dir", "edit_file", "search_replace", "search_code")
EXPAND_TYPES = frozenset({"tool.intent", "tool.result", "run.finished"})
STDERR_SECTION = re.compile(r"\[stderr\]\n(.*?)(?:\n\[exit_code=|\Z)", re.DOTALL)


def stderr_part(output: str | None) -> str:
    match = STDERR_SECTION.search(output or "")
    return match.group(1) if match else ""


def last_line(text: str) -> str:
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    return lines[-1][:200] if lines else ""


def find_key(obj, key):
    if isinstance(obj, dict):
        if key in obj and isinstance(obj[key], int):
            return obj[key]
        for value in obj.values():
            found = find_key(value, key)
            if found is not None:
                return found
    return None


def load_session(directory: Path, stats: Counter):
    with EventStore(directory, readonly=True) as store:
        events = store.read_events()
        artifacts = ArtifactStore(store.directory / "artifacts", store.run_id, readonly=True)
        for event in events:
            payload = event["payload"]
            if set(payload) == {"artifact_ref"}:
                if event["event_type"] not in EXPAND_TYPES:
                    # state.saved / context.prepared snapshots are large and irrelevant here.
                    stats[f"skipped_{event['event_type']}"] += 1
                    continue
                event["payload"] = json.loads(artifacts.read(payload["artifact_ref"]))
                stats["expanded_events"] += 1
                stats[f"expanded_{event['event_type']}"] += 1
    return events


def replay(runs: Path):
    stats = Counter()
    sessions = sorted(p.parent for p in runs.rglob("events.sqlite3"))
    old_kinds, new_kinds, transitions = Counter(), Counter(), Counter()
    per_tool = {}
    residue, residue_lines = [], Counter()
    path_denied_cases = []
    old_policy_recorded = 0
    old_policy_recomputed = 0
    new_policy = 0
    sessions_with_run_result = 0
    for directory in sessions:
        label = directory.relative_to(runs).as_posix()
        stats["sessions"] += 1
        events = load_session(directory, stats)
        names = {}
        for event in events:
            if event["event_type"] == "tool.intent":
                names[event["operation_id"]] = event["payload"].get("name")
            elif event["event_type"] == "run.finished":
                value = find_key(event["payload"], "policy_blocks")
                if value is not None:
                    old_policy_recorded += value
                    sessions_with_run_result += 1
        for event in events:
            if event["event_type"] != "tool.result":
                continue
            stats["tool_results"] += 1
            payload = event["payload"]
            name = names.get(event["operation_id"]) or payload.get("name")
            if payload.get("success"):
                continue
            stats["failed_results"] += 1
            old = payload.get("error_kind")
            error = payload.get("error") or ""
            # Old loop formula: +1 for "policy" in the error text, +1 more for kind policy_block.
            old_policy_recomputed += int("policy" in error.lower()) + int(old == "policy_block")
            new = old
            if name in FILE_TOOLS and old == "nonzero_exit":
                mapped = classify_rpc_failure(stderr_part(payload.get("output")))
                if mapped:
                    new = mapped[0]
            if new in POLICY_CODES:
                new_policy += 1
            if name not in FILE_TOOLS:
                continue
            old_kinds[old] += 1
            new_kinds[new] += 1
            transitions[f"{old} -> {new}"] += 1
            tool = per_tool.setdefault(name, Counter())
            tool[f"{old} -> {new}"] += 1
            if new == "path_denied":
                path_denied_cases.append(dict(session=label, seq=event["seq"], tool=name))
            if new == "nonzero_exit":
                line = last_line(stderr_part(payload.get("output")))
                residue_lines[line] += 1
                if len(residue) < 10:
                    residue.append(dict(session=label, seq=event["seq"], tool=name, last_stderr_line=line))
    return dict(
        schema="g1.fix15-replay.v1",
        runs_dir=runs.as_posix(),
        classification_version="v2",
        sessions=stats["sessions"],
        tool_results=stats["tool_results"],
        failed_results=stats["failed_results"],
        artifact_expansions=dict(sorted((k, v) for k, v in stats.items()
                                        if k.startswith(("expanded_", "skipped_")))),
        failed_file_tool_results=sum(old_kinds.values()),
        old_kinds=dict(sorted(old_kinds.items())),
        new_kinds=dict(sorted(new_kinds.items())),
        transitions=dict(sorted(transitions.items())),
        per_tool={k: dict(sorted(v.items())) for k, v in sorted(per_tool.items())},
        policy_blocks=dict(
            old_recorded_run_results=old_policy_recorded,
            old_recomputed_with_old_formula=old_policy_recomputed,
            sessions_with_run_result=sessions_with_run_result,
            new=new_policy,
            note="new = failed results (all tools) whose kind is in POLICY_CODES after G1 mapping",
        ),
        path_denied=dict(count=len(path_denied_cases), cases=path_denied_cases),
        residual_nonzero_exit=dict(
            count=new_kinds.get("nonzero_exit", 0),
            distinct_last_lines=dict(sorted(residue_lines.items())),
            examples=residue,
        ),
    )


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--runs", default=str(ROOT / "runs" / "fix15"))
    parser.add_argument("--out", default=str(ROOT / "docs" / "analysis" / "g1-fix15-replay.json"))
    args = parser.parse_args()
    report = replay(Path(args.runs))
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, indent=2, sort_keys=True, ensure_ascii=False) + "\n", encoding="utf-8")
    print(json.dumps({k: report[k] for k in ("sessions", "failed_results", "old_kinds", "new_kinds", "policy_blocks")},
                     indent=2, sort_keys=True))
    print("path_denied:", report["path_denied"]["count"], "residual:", report["residual_nonzero_exit"]["count"])


if __name__ == "__main__":
    main()
