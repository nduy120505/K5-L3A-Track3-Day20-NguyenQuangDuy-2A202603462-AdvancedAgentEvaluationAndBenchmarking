"""Block 3.4 — build, validate and freeze baseline_manifest.yaml (Gate 4)."""
from __future__ import annotations

import hashlib
import json
import math
import re
import subprocess
from datetime import datetime, timedelta, timezone
from pathlib import Path

from decimal import ROUND_CEILING, Decimal

import yaml

from .common import BENCH_DIR, CONFIG, HARNESS_DIR, ROOT, SLICES, load_yaml
from .preflight import check_lockfile, sha256_file, tree_sha256, verify_harness_pin

SHA1_RE = re.compile(r"^[0-9a-f]{40}$")
SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
ICT = timezone(timedelta(hours=7))


def harness_commit_sha(path: Path = HARNESS_DIR) -> dict:
    """Commit SHA of the team harness.
    * inside a git work tree whose top level is this lab folder: ``git rev-parse HEAD`` + ``dirty`` =
      (``git status --porcelain -- <path>`` non-empty), source "git";
    * otherwise (e.g. a zip hand-out, or the lab unpacked inside some unrelated outer repository whose HEAD says
      nothing about this harness): sha1 of the tree_sha256 string of the harness folder, source "content-sha1",
      dirty False.
    Return {"sha": 40-hex, "source": ..., "dirty": bool}."""
    try:
        top = subprocess.run(["git", "rev-parse", "--show-toplevel"], cwd=path, capture_output=True, text=True,
                             check=True).stdout.strip()
        if Path(top).resolve() != ROOT.resolve():
            raise subprocess.CalledProcessError(1, "git")
        sha = subprocess.run(["git", "rev-parse", "HEAD"], cwd=path, capture_output=True, text=True,
                             check=True).stdout.strip()
        dirty = subprocess.run(["git", "status", "--porcelain", "--", "."], cwd=path, capture_output=True,
                               text=True, check=True).stdout.strip() != ""
        if SHA1_RE.match(sha):
            return {"sha": sha, "source": "git", "dirty": dirty}
    except (OSError, subprocess.CalledProcessError):
        pass
    return {"sha": hashlib.sha1(tree_sha256(path).encode()).hexdigest(), "source": "content-sha1", "dirty": False}


def compute_budget_cap(full_run_cost_usd: float, sprint_plan: dict) -> float:
    """Hard budget cap for N21-N23 = full_run_cost x (sum of sprint full_runs + regression_runs) x (1 + safety_margin),
    rounded UP to the next cent (beware float noise: round to 6 decimals before the ceiling)."""
    runs = sum(int(v["full_runs"]) for v in sprint_plan["sprints"].values()) + int(sprint_plan["regression_runs"])
    raw = full_run_cost_usd * runs * (1 + float(sprint_plan["safety_margin"]))
    # round to 6 d.p. first (kills float noise such as 0.09000000000000001), then ceil to the cent in Decimal
    return float(Decimal(str(round(raw, 6))).quantize(Decimal("0.01"), rounding=ROUND_CEILING))


def build_manifest(team_name: str, baseline: dict, exclusions: list[dict], k: int, n_trials: int,
                   harness: str = "team", simulator: str = "ref", model: str = "team",
                   frozen_at: str | None = None) -> dict:
    """Assemble the manifest following the template in the lab guide (same keys, same order).

    * benchmark.repo_commit_sha  <- PIN.json commit_sha (only if the tree hash still matches PIN.json, else raise)
    * benchmark.task_ids_sha256  <- sha256 of the ORIGINAL slices/retail_dev_task_ids.json (must match SHA256SUMS)
    * benchmark.total_tasks      <- number of ids in that file; also add evaluated_tasks (after exclusions)
    * harness.git_commit_sha     <- harness_commit_sha() (the team's own commit) + sha_source + dirty
    * harness.release_sha / release_tree_match <- agent_harness/PIN.json and verify_harness_pin(HARNESS_DIR)
    * harness.system_prompt_sha256 <- sha256 of the prompt file of the harness used for the baseline
    * models.*                   <- SNAPSHOT ids (never aliases) + params from config/models.yaml
    * protocol.hard_budget_cap_usd_n21_n23 <- compute_budget_cap(baseline full_run_cost_usd, sprint_plan)
    * baseline_metrics           <- rounded: rates 4 d.p., USD 4 d.p., seconds 2 d.p.
    * environment                <- python version, requirements.lock sha256 and the INSTALLED versions
                                    (check_lockfile); refuse to build if the lockfile check fails
    """
    registry = load_yaml(CONFIG / "models.yaml")
    guard = load_yaml(CONFIG / "eval_config.yaml")["guardrails"]
    pin = json.loads((BENCH_DIR / "PIN.json").read_text())
    rel = baseline["reliability"]
    econ = baseline["economics"]
    bench_tree = tree_sha256(BENCH_DIR)
    if bench_tree != pin["tree_sha256"]:
        raise ValueError(f"benchmark tree {bench_tree} does not match PIN.json {pin['tree_sha256']} — refusing to freeze")
    lock = check_lockfile(ROOT / "requirements.lock")
    if not lock["ok"]:
        raise ValueError("installed packages do not match requirements.lock: " + "; ".join(lock["mismatches"]))
    task_file = SLICES / "retail_dev_task_ids.json"
    task_sha = sha256_file(task_file)
    sums = {}
    for line in (SLICES / "SHA256SUMS").read_text().splitlines():
        if line.strip() and not line.startswith("#"):
            digest, listed = line.split(maxsplit=1)
            sums[listed.lstrip("*")] = digest.lower()
    if sums.get(task_file.name) != task_sha:
        raise ValueError("slices/retail_dev_task_ids.json does not match SHA256SUMS — refusing to freeze")
    task_ids = json.loads(task_file.read_text())["task_ids"]
    excluded = {e["id"] for e in exclusions}

    harness_pin = json.loads((HARNESS_DIR / "PIN.json").read_text())
    harness_check = verify_harness_pin(HARNESS_DIR)
    commit = harness_commit_sha()
    prompt_path = ROOT / registry["harnesses"][harness]["system_prompt"]
    target, sim = registry["targets"][model], registry["simulators"][simulator]
    sprint_plan = load_yaml(CONFIG / "sprint_plan.yaml")
    frozen_at = frozen_at or datetime.now(ICT).isoformat(timespec="seconds")
    lo, hi = rel["pass_k_bootstrap_ci"]

    return {
        "team_name": team_name,
        "frozen_at": frozen_at,
        "milestone": "C-M1",
        "benchmark": {
            "name": "tau2-bench-retail",
            "upstream": pin["upstream"],
            "version": pin["version"],
            "repo_commit_sha": pin["commit_sha"],
            "tree_sha256": bench_tree,
            "task_ids_file": "slices/retail_dev_task_ids.json",
            "task_ids_sha256": task_sha,
            "total_tasks": len(task_ids),
            "evaluated_tasks": len([t for t in task_ids if t not in excluded]),
            "clean_task_ids_file": "slices/retail_dev_clean_task_ids.json",
            "audit_exclusions": [{"id": e["id"], "reason": e["reason"]} for e in exclusions],
        },
        "harness": {
            "git_commit_sha": commit["sha"],
            "sha_source": commit["source"],
            "dirty": commit["dirty"],
            "release": harness_pin["release"],
            "release_sha": harness_pin["release_sha"],
            "release_tree_match": harness_check["ok"],
            "config": harness,
            "system_prompt_file": registry["harnesses"][harness]["system_prompt"],
            "system_prompt_sha256": sha256_file(prompt_path),
        },
        "models": {
            "target_model": target["snapshot"],
            "target_params": dict(target["params"]),
            "user_simulator": sim["snapshot"],
            "user_simulator_params": dict(sim["params"]),
        },
        "protocol": {
            "k": int(k),
            "n_trials": int(n_trials),
            "pass_k_estimator": "unbiased C(c,k)/C(n,k), mean over tasks",
            "trial_outcome": "final attempt; error counts as fail",
            "max_turns": guard["max_turns"],
            "max_retries": guard["max_retries"],
            "request_timeout_sec": guard["request_timeout_sec"],
            "seed": load_yaml(CONFIG / "eval_config.yaml")["seed"],
            "per_run_budget_cap_usd": guard["max_budget_usd"],
            "hard_budget_cap_usd_n21_n23": compute_budget_cap(econ["full_run_cost_usd"], sprint_plan),
        },
        "baseline_metrics": {
            "pass_1": round(rel["pass_1"], 4),
            "ci_95_pass_1_wilson": [round(x, 4) for x in rel["pass_1_wilson_ci"]],
            "pass_k": round(rel["pass_k"], 4),
            "ci_95_pass_k": [round(lo, 4), round(hi, 4)],
            "cost_per_solved_task_usd": round(econ["cost_per_solved_task_usd"], 4),
            "latency_per_solved_task_sec": round(econ["latency_per_solved_task_sec"], 2),
            "p50_latency_sec": round(econ["p50_latency_sec"], 2),
            "p95_latency_sec": round(econ["p95_latency_sec"], 2),
            "eval_overhead_usd": round(econ["eval_overhead_usd"], 4),
            "full_run_cost_usd": round(econ["full_run_cost_usd"], 4),
        },
        "environment": {
            "python": lock["python"],
            "requirements_lock_sha256": sha256_file(ROOT / "requirements.lock"),
            "packages": lock["packages"],
        },
    }


def validate_manifest(m: dict) -> list[str]:
    """Gate 4 checks. Return problems (empty == OK):
      * team_name set and not a template placeholder (contains '<' or '>');
      * frozen_at parses as ISO-8601 WITH a timezone offset;
      * benchmark.repo_commit_sha and harness.git_commit_sha are 40 lowercase hex;
        benchmark.task_ids_sha256 and harness.system_prompt_sha256 are 64 lowercase hex;
      * models.target_model / models.user_simulator present and contain neither 'latest' nor 'preview';
      * protocol: 1 <= k <= n_trials (ints) and hard_budget_cap_usd_n21_n23 > 0;
      * baseline_metrics: pass_1, pass_k in [0, 1]; ci_95_pass_k = [lo, hi] with lo <= pass_k <= hi;
        cost/latency/overhead values >= 0;
      * every audit_exclusions entry has id and reason in {Ambiguous-Instruction, Checker-Bug}.
      * harness.dirty is not True: a manifest frozen from uncommitted harness changes is not reproducible.
    """
    problems: list[str] = []

    def get(*path):
        d = m
        for p in path:
            if not isinstance(d, dict) or p not in d:
                return None
            d = d[p]
        return d

    def isnum(x):
        return isinstance(x, (int, float)) and not isinstance(x, bool)

    team = get("team_name")
    if not isinstance(team, str) or not team.strip() or "<" in team or ">" in team:
        problems.append(f"team_name missing or a template placeholder: {team!r}")
    try:
        ts = datetime.fromisoformat(str(get("frozen_at")))
        if ts.tzinfo is None or ts.utcoffset() is None:
            problems.append("frozen_at has no timezone offset")
    except ValueError:
        problems.append(f"frozen_at is not ISO-8601: {get('frozen_at')!r}")
    for path, rx, what in ((("benchmark", "repo_commit_sha"), SHA1_RE, "40 lowercase hex"),
                           (("harness", "git_commit_sha"), SHA1_RE, "40 lowercase hex"),
                           (("benchmark", "task_ids_sha256"), SHA256_RE, "64 lowercase hex"),
                           (("harness", "system_prompt_sha256"), SHA256_RE, "64 lowercase hex")):
        v = get(*path)
        if not isinstance(v, str) or not rx.match(v):
            problems.append(f"{'.'.join(path)} must be {what}: {v!r}")
    for key in ("target_model", "user_simulator"):
        v = get("models", key)
        if not isinstance(v, str) or not v:
            problems.append(f"models.{key} missing")
        elif "latest" in v.lower() or "preview" in v.lower():
            problems.append(f"models.{key} is a moving alias, not a snapshot: {v!r}")
    k, n, cap = get("protocol", "k"), get("protocol", "n_trials"), get("protocol", "hard_budget_cap_usd_n21_n23")
    if get("protocol") is None:
        problems.append("protocol section missing")
    else:
        if not (isinstance(k, int) and not isinstance(k, bool) and isinstance(n, int) and not isinstance(n, bool)
                and 1 <= k <= n):
            problems.append(f"protocol needs integers 1 <= k <= n_trials, got k={k!r}, n_trials={n!r}")
        if not isnum(cap) or cap <= 0:
            problems.append(f"protocol.hard_budget_cap_usd_n21_n23 must be > 0: {cap!r}")
    bm = get("baseline_metrics")
    if not isinstance(bm, dict):
        problems.append("baseline_metrics section missing")
    else:
        for key in ("pass_1", "pass_k"):
            if not isnum(bm.get(key)) or not 0 <= bm[key] <= 1:
                problems.append(f"baseline_metrics.{key} must be in [0, 1]: {bm.get(key)!r}")
        ci = bm.get("ci_95_pass_k")
        if not (isinstance(ci, list) and len(ci) == 2 and all(isnum(x) for x in ci) and isnum(bm.get("pass_k"))
                and ci[0] <= bm["pass_k"] <= ci[1]):
            problems.append(f"baseline_metrics.ci_95_pass_k must be [lo, hi] with lo <= pass_k <= hi: {ci!r}")
        for key in ("cost_per_solved_task_usd", "latency_per_solved_task_sec", "p95_latency_sec", "eval_overhead_usd"):
            if not isnum(bm.get(key)) or bm[key] < 0:
                problems.append(f"baseline_metrics.{key} must be >= 0: {bm.get(key)!r}")
    for e in get("benchmark", "audit_exclusions") or []:
        if not isinstance(e, dict) or not e.get("id") or e.get("reason") not in {"Ambiguous-Instruction", "Checker-Bug"}:
            problems.append(f"invalid audit exclusion entry: {e!r}")
    if get("harness", "dirty") is True:
        problems.append("harness.dirty is True: freeze from a committed harness")
    return problems


def write_manifest(m: dict, path: Path) -> None:
    problems = validate_manifest(m)
    if problems:
        raise ValueError("manifest invalid:\n - " + "\n - ".join(problems))
    path.write_text("# Frozen baseline contract — Milestone C-M1. Do NOT edit by hand after the freeze.\n"
                    + yaml.safe_dump(m, sort_keys=False, allow_unicode=True), encoding="utf-8")
