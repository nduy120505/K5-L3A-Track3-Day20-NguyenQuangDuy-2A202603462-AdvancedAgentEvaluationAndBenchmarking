"""Block 3.3 — 5-bucket MECE failure breakdown of the dev-baseline run.

Every FAILED trial (final attempt status 'fail' or 'error') gets exactly ONE bucket: the first rule that fires.

  5a Harness / Infra Error        status == 'error' OR termination_reason in {'infra_error', 'max_turns'}
  4 Simulator / Ambiguity Breakdown   audit.sim_drift_evidence(...) fires OR audit.has_uncertainty(...)
  2 Tool Schema / Arg Error       a WRITE tool call returned "Error: ..." and no LATER call to the same tool name
                                  succeeded (the agent never recovered)
  1 Policy / Reasoning Violation  replaying the successful write calls in order on a fresh env, at least one
                                  violates policy_rules.check_action (evaluated on the DB *before* that call)
  5b Harness / Infra Error        some TOOL message contains "[truncated by harness]" AND the trajectory has no
                                  successful write call (the agent never saw the data it needed)
  3 Context / State Tracking Loss  the agent performed FEWER successful write calls than the golden answer has,
                                  or wrote to an order that no golden action touches
  Other                           none of the above (should stay < 15 %)

Evaluation order: 5a -> 4 -> 2 -> 1 -> 5b -> 3 -> Other (MECE by construction).
"""
from __future__ import annotations

import copy
import json
from collections import Counter

from benchmarks.tau2_bench_lite import RetailEnv, WRITE_TOOLS, load_fresh_db

from . import audit
from .common import FAILURE_BUCKETS, OTHER_BUCKET, tool_calls_with_results, user_messages
from .ofat import final_attempts
from .policy_rules import check_action

TRUNC = "[truncated by harness]"


def classify_failure(rec: dict, task: dict, rules: dict, fresh_db: dict | None = None) -> tuple[str, str]:
    """Return (bucket, evidence) for ONE failed final attempt."""
    fresh_db = fresh_db or load_fresh_db()
    calls = tool_calls_with_results(rec)
    good_writes = audit.successful_write_calls(rec)
    policy, tool, state, sim, infra = FAILURE_BUCKETS

    # 5a — harness / infra: aborted attempt or harness limit
    if rec.get("status") == "error" or rec.get("termination_reason") in {"infra_error", "max_turns"}:
        return infra, f"5a: status={rec.get('status')}, termination_reason={rec.get('termination_reason')}"

    # 4 — simulator drift or unresolved ambiguity on the user side
    drift = audit.sim_drift_evidence(rec, task, fresh_db, rules)
    if drift:
        return sim, f"4: {drift}"
    if audit.has_uncertainty(rec, rules):
        marker = next(mk for txt in user_messages(rec) for mk in rules["uncertainty_markers"] if mk in txt.lower())
        return sim, f"4: user uncertainty marker '{marker}'"

    # 2 — a write call errored and the agent never recovered with a later successful call to the same tool
    for i, (tc, result) in enumerate(calls):
        if tc["name"] in WRITE_TOOLS and str(result).startswith("Error"):
            recovered = any(later["name"] == tc["name"] and not str(later_res).startswith("Error")
                            for later, later_res in calls[i + 1:])
            if not recovered:
                return tool, f"2: {tc['name']} ({tc['id']}) returned '{str(result)[:80]}' and was never retried successfully"

    # 1 — replay successful writes on a fresh env, checking the policy BEFORE each write
    env = RetailEnv(db=copy.deepcopy(fresh_db))
    for tc in good_writes:
        violated = check_action(env.db, tc["name"], tc["arguments"])
        if violated:
            return policy, (f"1: {tc['name']} on {tc['arguments'].get('order_id')} violates {', '.join(violated)} "
                            f"(args {json.dumps(tc['arguments'], sort_keys=True)[:90]})")
        env.call(tc["name"], tc["arguments"])

    # 5b — the harness truncated a tool output and the agent never wrote anything
    truncated = [m for m in rec["messages"] if m["role"] == "tool" and TRUNC in str(m.get("content", ""))]
    if truncated and not good_writes:
        return infra, (f"5b: {len(truncated)} tool output(s) cut by the harness ({truncated[0].get('name')}, "
                       f"{truncated[0].get('tool_call_id')}) and no successful write")

    # 3 — state tracking: fewer writes than the golden answer, or a write on an order the golden never touches
    golden_orders = {a["arguments"].get("order_id") for a in task["golden_actions"] if a["name"] in WRITE_TOOLS}
    n_golden = sum(a["name"] in WRITE_TOOLS for a in task["golden_actions"])
    if len(good_writes) < n_golden:
        return state, f"3: {len(good_writes)} successful write(s) vs {n_golden} in the golden answer"
    stray = [tc["arguments"].get("order_id") for tc in good_writes if tc["arguments"].get("order_id") not in golden_orders]
    if stray:
        return state, f"3: wrote to order(s) {', '.join(map(str, stray))} that no golden action touches"

    return OTHER_BUCKET, (f"no rule fired: {len(good_writes)} successful write(s), termination="
                          f"{rec.get('termination_reason')}")


def failure_breakdown(records: list[dict], tasks: dict, rules: dict) -> list[dict]:
    """One row per failed trial, sorted by (task_id, trial): task_id, trial, attempt, status, bucket, evidence."""
    fresh = load_fresh_db()
    rows = []
    for (tid, trial), r in sorted(final_attempts(records).items()):
        if r["status"] == "pass":
            continue
        bucket, ev = classify_failure(r, tasks[tid], rules, fresh)
        rows.append({"task_id": tid, "trial": trial, "attempt": r["attempt"], "status": r["status"],
                     "bucket": bucket, "evidence": ev})
    return rows


def prioritise(rows: list[dict], leverage: dict[str, float]) -> list[dict]:
    """Frequency x Fix-Leverage matrix. One row per bucket in FAILURE_BUCKETS + [OTHER_BUCKET] with keys
    bucket, count, share (= count / total failures, round 4), leverage, priority_score (= share * leverage,
    round 4), rank (1 = highest score; ties broken by higher count, then bucket name). Sorted by rank."""
    counts = Counter(r["bucket"] for r in rows)
    total = len(rows)
    out = []
    for bucket in FAILURE_BUCKETS + [OTHER_BUCKET]:
        share = round(counts[bucket] / total, 4) if total else 0.0
        lev = float(leverage.get(bucket, 0.0))
        out.append({"bucket": bucket, "count": counts[bucket], "share": share, "leverage": lev,
                    "priority_score": round(share * lev, 4)})
    out.sort(key=lambda r: (-r["priority_score"], -r["count"], r["bucket"]))
    for rank, r in enumerate(out, start=1):
        r["rank"] = rank
    return out
