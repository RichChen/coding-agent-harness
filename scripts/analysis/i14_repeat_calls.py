"""I-14 measurement: how much do repeated identical tool calls explain fix15 runs
that ended with stop_reason == "max_model_calls"?

Offline and read-only: reads runs/fix15/*/*/*/summary.json and each run's
session event store (EventStore readonly + ArtifactStore readonly). No API calls.

Tool-call source: ``state.saved`` events whose payload.response is not null,
``response.tool_calls`` (one such event per model call, deduplicated by
step_number, last one wins). Payloads stored as {"artifact_ref": ...} (>16 KiB)
are expanded exactly as RunSession._expand does; the count is reported.

call_key reproduces RepeatCallDetector.observe in src/runtime/tool_intervention.py:
    json.dumps([name, arguments], sort_keys=True, ensure_ascii=False, allow_nan=False)
Calls with parse_error or non-dict arguments get a separate key built from
name + raw_arguments (the detector itself ignores them); they are counted.
The real RepeatCallDetector class is also run on every turn to see whether it
would have fired.

Usage: .venv/Scripts/python.exe -I scripts/analysis/i14_repeat_calls.py
"""
from __future__ import annotations

import json
import statistics
import sys
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from src.runtime.tool_intervention import RepeatCallDetector  # noqa: E402
from src.tracing.artifacts import ArtifactStore  # noqa: E402
from src.tracing.store import EventStore  # noqa: E402

RUNS = ROOT / "runs" / "fix15"
OUT = ROOT / "docs" / "analysis" / "i14-repeat-calls.json"
THRESHOLDS = (3, 5)
STREAK_BINS = (3, 5, 10)


def call_key(name, arguments):
    """Same expression as RepeatCallDetector.observe (line ~300)."""
    return json.dumps([name, arguments], sort_keys=True, ensure_ascii=False, allow_nan=False)


def load_turns(session_dir: Path):
    """Return (turns, expanded_count, tool_intent_count, settled_count, intervention_events)."""
    expanded = 0
    with EventStore(session_dir, readonly=True) as store:
        artifacts = ArtifactStore(store.directory / "artifacts", store.run_id, readonly=True)
        events = store.read_events()
        for ev in events:
            payload = ev["payload"]
            if set(payload) == {"artifact_ref"}:
                ev["payload"] = json.loads(artifacts.read(payload["artifact_ref"]))
                expanded += 1
    by_step = {}
    for ev in events:
        if ev["event_type"] != "state.saved":
            continue
        p = ev["payload"]
        if p.get("response") is None:
            continue
        by_step[p.get("step_number")] = p["response"].get("tool_calls") or []
    turns = [by_step[k] for k in sorted(by_step)]
    intents = sum(1 for ev in events if ev["event_type"] == "tool.intent")
    settled = sum(1 for ev in events if ev["event_type"] == "model.settled")
    return turns, expanded, intents, settled


def keys_for_turn(calls):
    out = []
    bad = 0
    for c in calls:
        args = c.get("arguments")
        if c.get("parse_error") or not isinstance(args, dict):
            bad += 1
            out.append(call_key(c.get("name"), {"__unparsed__": c.get("raw_arguments")}))
        else:
            out.append(call_key(c.get("name"), args))
    return out, bad


def streaks(seq):
    """Lengths of maximal runs of equal consecutive elements."""
    out, prev, n = [], object(), 0
    for x in seq:
        if x == prev:
            n += 1
        else:
            if n:
                out.append(n)
            prev, n = x, 1
    if n:
        out.append(n)
    return out


def analyse_run(summary_path: Path):
    run_dir = summary_path.parent
    summary = json.loads(summary_path.read_text(encoding="utf-8"))
    turns, expanded, intents, settled = load_turns(run_dir / "session")
    flat, bad = [], 0
    turn_keys = []
    for calls in turns:
        k, b = keys_for_turn(calls)
        flat.extend(k)
        bad += b
        turn_keys.append(k)
    seen, repeats = set(), 0
    for k in flat:
        if k in seen:
            repeats += 1
        seen.add(k)
    counts = {}
    for k in flat:
        counts[k] = counts.get(k, 0) + 1
    st = streaks(flat)

    # Detector-faithful view: single-call turns only; any other turn resets.
    det = RepeatCallDetector()
    fired_request = None
    turn_streak_seq = []  # per-turn: key if single clean call else unique marker
    for i, calls in enumerate(turns):
        objs = [SimpleNamespace(name=c.get("name"), arguments=c.get("arguments"),
                                parse_error=c.get("parse_error")) for c in calls]
        if det.observe(objs, request=i) and fired_request is None:
            fired_request = i
        if len(calls) == 1 and not calls[0].get("parse_error") and isinstance(calls[0].get("arguments"), dict):
            turn_streak_seq.append(turn_keys[i][0])
        else:
            turn_streak_seq.append(("reset", i))
    turn_st = [s for s in streaks(turn_streak_seq)]
    turn_st_real = []  # streaks of real keys only (drop reset markers)
    prev, n = None, 0
    for x in turn_streak_seq:
        if isinstance(x, tuple):
            if n:
                turn_st_real.append(n)
            prev, n = None, 0
        elif x == prev:
            n += 1
        else:
            if n:
                turn_st_real.append(n)
            prev, n = x, 1
    if n:
        turn_st_real.append(n)

    rec = dict(
        task=summary["task_id"],
        profile=summary.get("profile"),
        run=run_dir.name,
        stop_reason=summary.get("stop_reason"),
        solved=summary.get("solved"),
        summary_model_calls=summary.get("model_calls"),
        summary_tool_calls=summary.get("tool_calls"),
        model_calls=len(turns),
        model_settled_events=settled,
        tool_calls=len(flat),
        tool_intent_events=intents,
        unparsed_calls=bad,
        distinct_keys=len(counts),
        max_key_total=max(counts.values()) if counts else 0,
        longest_streak=max(st) if st else 0,
        repeat_calls=repeats,
        repeat_fraction=(repeats / len(flat)) if flat else 0.0,
        multi_call_turns=sum(1 for t in turns if len(t) > 1),
        turn_longest_streak=max(turn_st_real) if turn_st_real else 0,
        detector_would_fire=fired_request is not None,
        detector_first_fire_turn=fired_request,
        artifact_refs_expanded=expanded,
    )
    for n in THRESHOLDS:
        rec[f"saved_tool_calls_n{n}"] = sum(max(0, s - n) for s in st)
        rec[f"saved_model_calls_n{n}"] = sum(max(0, s - n) for s in turn_st_real)
    return rec


def pct(values, q):
    if not values:
        return None
    v = sorted(values)
    k = (len(v) - 1) * q
    lo, hi = int(k), min(int(k) + 1, len(v) - 1)
    return round(v[lo] + (v[hi] - v[lo]) * (k - lo), 3)


def dist(values):
    return dict(n=len(values), median=pct(values, .5), p75=pct(values, .75),
                max=max(values) if values else None,
                mean=round(statistics.fmean(values), 3) if values else None)


def aggregate(recs):
    tot_calls = sum(r["tool_calls"] for r in recs)
    tot_rep = sum(r["repeat_calls"] for r in recs)
    agg = dict(
        runs=len(recs),
        tool_calls=dist([r["tool_calls"] for r in recs]),
        model_calls=dist([r["model_calls"] for r in recs]),
        distinct_keys=dist([r["distinct_keys"] for r in recs]),
        max_key_total=dist([r["max_key_total"] for r in recs]),
        longest_streak=dist([r["longest_streak"] for r in recs]),
        repeat_fraction_per_run=dist([r["repeat_fraction"] for r in recs]),
        pooled_repeat_fraction=round(tot_rep / tot_calls, 4) if tot_calls else None,
        pooled_repeat_calls=tot_rep, pooled_tool_calls=tot_calls,
        runs_streak_ge={str(b): sum(1 for r in recs if r["longest_streak"] >= b) for b in STREAK_BINS},
        runs_max_key_total_ge={str(b): sum(1 for r in recs if r["max_key_total"] >= b) for b in (3, 5, 10)},
        detector_would_fire_runs=sum(1 for r in recs if r["detector_would_fire"]),
        multi_call_turn_share=round(sum(r["multi_call_turns"] for r in recs)
                                    / max(1, sum(r["model_calls"] for r in recs)), 4),
    )
    for n in THRESHOLDS:
        saved_t = [r[f"saved_tool_calls_n{n}"] for r in recs]
        saved_m = [r[f"saved_model_calls_n{n}"] for r in recs]
        agg[f"hard_stop_n{n}"] = dict(
            saved_tool_calls_total=sum(saved_t),
            saved_tool_calls_share_of_all=round(sum(saved_t) / tot_calls, 4) if tot_calls else None,
            runs_with_any_saving=sum(1 for s in saved_m if s > 0),
            saved_model_calls=dist(saved_m),
            saved_model_calls_total=sum(saved_m),
            runs_saving_ge_10_model_calls=sum(1 for s in saved_m if s >= 10),
            runs_saving_ge_20_model_calls=sum(1 for s in saved_m if s >= 20),
        )
    return agg


def main():
    paths = sorted(RUNS.glob("*/*/*/summary.json"))
    recs = [analyse_run(p) for p in paths]
    recs.sort(key=lambda r: (r["task"], r["profile"], r["run"]))
    cap = None
    first = next((r for r in recs if r["stop_reason"] == "max_model_calls"), None)
    if first:
        cap = first["model_calls"]
    caps = sorted({r["model_calls"] for r in recs if r["stop_reason"] == "max_model_calls"})

    hit = [r for r in recs if r["stop_reason"] == "max_model_calls"]
    done = [r for r in recs if r["stop_reason"] == "completed"]
    other = [r for r in recs if r["stop_reason"] not in ("max_model_calls", "completed")]
    profiles = sorted({r["profile"] for r in recs})
    result = dict(
        method=dict(
            runs_glob="runs/fix15/*/*/*/summary.json",
            stop_field="summary.json: stop_reason == 'max_model_calls'",
            tool_call_source="state.saved events with non-null response -> response.tool_calls, deduped by step_number",
            call_key="json.dumps([name, arguments], sort_keys=True, ensure_ascii=False, allow_nan=False)",
            note="intervention config of fix15 profiles: E-new=result_explanation, N=next_action, "
                 "U-new=none; none used repeat_reminder, so RepeatCallDetector never ran in these runs. "
                 "detector_would_fire is an offline replay of the real class.",
        ),
        total_runs=len(recs),
        stop_reason_counts={s: sum(1 for r in recs if r["stop_reason"] == s)
                            for s in sorted({str(r["stop_reason"]) for r in recs})},
        model_calls_at_cap_values=caps,
        artifact_refs_expanded_total=sum(r["artifact_refs_expanded"] for r in recs),
        artifact_refs_expanded_max_hit_runs=sum(r["artifact_refs_expanded"] for r in hit),
        consistency=dict(
            runs_model_calls_mismatch_summary=[f'{r["task"]}/{r["profile"]}/{r["run"]}' for r in recs
                                               if r["model_calls"] != r["summary_model_calls"]],
            runs_tool_calls_mismatch_summary=[f'{r["task"]}/{r["profile"]}/{r["run"]}' for r in recs
                                              if r["tool_calls"] != r["summary_tool_calls"]],
            runs_tool_calls_mismatch_intents=[f'{r["task"]}/{r["profile"]}/{r["run"]}' for r in recs
                                              if r["tool_calls"] != r["tool_intent_events"]],
            runs_with_unparsed_calls=sum(1 for r in recs if r["unparsed_calls"]),
        ),
        max_model_calls_runs=aggregate(hit),
        max_model_calls_by_profile={p: aggregate([r for r in hit if r["profile"] == p])
                                    for p in profiles if any(r["profile"] == p for r in hit)},
        completed_runs=aggregate(done),
        completed_by_profile={p: aggregate([r for r in done if r["profile"] == p])
                              for p in profiles if any(r["profile"] == p for r in done)},
        other_stop_runs=[dict(task=r["task"], profile=r["profile"], run=r["run"], stop_reason=r["stop_reason"],
                              model_calls=r["model_calls"], longest_streak=r["longest_streak"]) for r in other],
        per_run=recs,
    )
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    brief = {k: v for k, v in result.items() if k not in ("per_run",)}
    print(json.dumps(brief, ensure_ascii=False, indent=1, sort_keys=True))


if __name__ == "__main__":
    main()
