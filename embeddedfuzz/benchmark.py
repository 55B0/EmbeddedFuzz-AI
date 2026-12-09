"""Reproducible local comparison with separate search and confirmation budgets."""

import argparse
import json
import os
import platform
import random
import time
from collections import Counter
from importlib.metadata import version
from pathlib import Path
from tempfile import mkdtemp

from .agent import mock_model, run as run_agent
from .analysis import confirm, symptom
from .generators import CORPUS, candidates, frame, mutations
from .harness import execute
from .provider import MODEL, OpenRouter
from .replay import binary_hash, save


# Evaluator only. These probes are never passed to generation or feedback.
FAULTS = {
    "fault-1": ("F001", "echo-truncated", frame(3, bytes(64))),
    "fault-2": ("F002", "sensor-alias", frame(2, b"\xff")),
    "fault-3": ("F003", "trailing-data-ignored", frame(1) + b"x"),
}
STRATEGIES = ("random", "mutation", "boundary", "protocol", "guided",
              "agent", "agent-blind")
NORMAL = {"SUCCESS", "EXPECTED_REJECTION"}


def write(path, data):
    path.write_text(json.dumps(data, indent=2, allow_nan=False), encoding="utf-8")


def check_builds(build):
    targets = {}
    for name in ("reference", *FAULTS):
        target = build / (name + (".exe" if os.name == "nt" else ""))
        digest = binary_hash(target)
        for variant, (_, signature, probe) in FAULTS.items():
            result = execute(target, probe, trace=True)
            valid = symptom(result) == signature if variant == name else result.classification in NORMAL
            if result.coverage is None or not valid:
                raise ValueError(f"{target} failed preflight for {variant}, check build flags")
        targets[name] = (target, digest)
    return targets


def trial(folder, target, digest, strategy, seed, mode, args):
    folder.mkdir()
    fault_id, signature, _ = FAULTS[target.stem]
    count = args.count if mode == "count" else 100
    seconds = 300 if mode == "count" else args.seconds
    cases = []
    model_report = {}
    initial = {"strategy": strategy, "seed": seed, "mode": mode,
               "target": target.name, "sha256": digest}
    started = time.monotonic()
    deadline = started + seconds

    def dispatch(request):
        if time.monotonic() >= deadline:
            return None
        result = execute(target, request, trace=True, deadline=deadline)
        if result.classification == "HARNESS_ERROR":
            raise OSError("target launch failed")
        completed = time.monotonic() - started
        index = len(cases) + 1
        save(folder / f"case-{index:04d}.json", result, digest, source=strategy,
             generation={**initial, "index": index, "completed_s": completed})
        cases.append((result, completed))
        if completed > seconds or result.classification == "RUN_DEADLINE":
            return None
        return result

    if strategy.startswith("agent"):
        model = OpenRouter(seed) if args.openrouter else mock_model
        model_report = run_agent(target, folder, count=count, max_calls=args.calls,
                                 feedback=strategy == "agent", model=model, seconds=seconds,
                                 dispatch=dispatch, deadline=deadline)
        stop = model_report["stop"]
    else:
        pool = list(CORPUS)
        visited = 0
        inputs = mutations(seed, pool) if strategy == "guided" else candidates(strategy, seed)
        stop = "exhausted"
        for request in inputs:
            result = dispatch(request)
            if result is None:
                stop = "deadline"
                break
            if strategy == "guided" and result.coverage and result.coverage & ~visited:
                visited |= result.coverage
                if request and request not in pool:
                    pool.append(request)
            if len(cases) == count:
                stop = "complete"
                break

    search_s = time.monotonic() - started
    if mode == "time" and stop == "complete":
        stop = "safety_cap"
    if stop == "model_timeout" and search_s >= seconds:
        stop = "deadline"
    outcomes = Counter()
    mask = 0
    first = None
    confirmed = []
    unstable = []
    unknown = []
    seen = set()
    evaluation_start = time.monotonic()
    for index, (result, elapsed) in enumerate(cases, 1):
        if elapsed > seconds or result.classification == "RUN_DEADLINE":
            continue
        seen.add(result.request)
        outcomes[result.classification] += 1
        if result.coverage is None:
            mask = None
        elif mask is not None:
            mask |= result.coverage
        if result.classification in NORMAL:
            continue
        if not confirm(target, result):
            unstable.append(index)
        elif symptom(result) == signature:
            confirmed.append(index)
            if first is None:
                first = {"execution": index, "seconds": elapsed, "id": fault_id}
        else:
            unknown.append(index)
    requests = model_report.get("provider_requests", [])
    tokens = [(item.get("usage") or {}).get("total_tokens") for item in requests]
    attempts = model_report.get("attempts", [])
    row = {
        **initial, "stop": stop, "search_s": search_s,
        "target_s": sum(r.elapsed_ms for r, _ in cases) / 1000,
        "evaluation_s": time.monotonic() - evaluation_start,
        "generated": len(attempts) if attempts else len(cases),
        "accepted": sum("response" in item for item in attempts) if attempts else len(cases),
        "dispatched": len(cases), "in_budget": sum(outcomes.values()),
        "duplicates": sum(outcomes.values()) - len(seen), "outcomes": dict(outcomes),
        "checkpoints": mask.bit_count() if mask is not None else None,
        "checkpoint_mask": mask,
        "first": first, "confirmed": confirmed, "unstable": unstable, "unclassified": unknown,
        "calls": model_report.get("calls", 0),
        "invalid_responses": sum(a.get("error") == "invalid_response" for a in attempts),
        "tokens": sum(tokens) if tokens and all(type(n) is int for n in tokens) else None,
        "folder": folder.name,
    }
    write(folder / "trial.json", row)
    return row


def report(folder, rows, model):
    write(folder / "results.json", rows)
    lines = ["# Protocol benchmark", "", f"Model condition: {model}", "",
             "Counts below are distinct replay-confirmed fault IDs across three targets per seed.",
             "Rows with fewer than three targets are partial. Scripted runs test the workflow only.",
             "", "| Budget | Seed | Strategy | Targets | Executions in budget | Known IDs |",
             "|---|---|---|---:|---:|---|"]
    groups = {}
    for row in rows:
        key = (row["mode"], row["seed"], row["strategy"])
        groups.setdefault(key, []).append(row)
    for (mode, seed, strategy), group in sorted(groups.items()):
        ids = sorted({r["first"]["id"] for r in group if r["first"]})
        total = sum(r["in_budget"] for r in group)
        lines.append(f"| {mode} | {seed} | {strategy} | {len(group)} | {total} "
                     f"| {', '.join(ids) or '—'} |")
    lines += ["",
             "Each row covers one target and seed. A dash means no confirmed discovery.",
             "Checkpoint hits use the 12 version 1 parser checkpoints.", "",
             "| Budget | Seed | Target | Strategy | In budget | Hits | First bug | Test | Seconds | Stop |",
             "|---|---|---|---|---:|---:|---|---:|---:|---|"]
    for row in rows:
        first = row["first"]
        discovery = (f"{first['id']} | {first['execution']} | {first['seconds']:.4f}"
                     if first else "— | — | —")
        lines.append(f"| {row['mode']} | {row['seed']} | {row['target']} | {row['strategy']} "
                     f"| {row['in_budget']} | {row['checkpoints']} | {discovery} | {row['stop']} |")
    (folder / "report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--build", type=Path, default=Path("build"))
    parser.add_argument("--output", type=Path, default=Path("artifacts"))
    parser.add_argument("--seeds", nargs="+", type=int, default=[42])
    parser.add_argument("--count", type=int, default=12)
    parser.add_argument("--seconds", type=float, default=0.25)
    parser.add_argument("--mode", choices=("count", "time", "both"), default="both")
    parser.add_argument("--calls", type=int, default=48, help="Per agent trial")
    parser.add_argument("--openrouter", action="store_true")
    args = parser.parse_args()
    modes = ["count", "time"] if args.mode == "both" else [args.mode]
    if not (1 <= args.count <= 100 and 0 < args.seconds <= 300 and 1 <= args.calls <= 200):
        parser.error("count 1–100, seconds (0, 300], calls 1–200")
    if not 1 <= len(args.seeds) <= 10 or len(set(args.seeds)) != len(args.seeds):
        parser.error("provide 1–10 distinct seeds")
    if args.openrouter:
        if args.calls * 6 * len(args.seeds) * len(modes) > 48:
            parser.error("hosted run exceeds 48-call ceiling, reduce --calls, seeds or modes")
        if not os.getenv("OPENROUTER_API_KEY"):
            parser.error("Set OPENROUTER_API_KEY for --openrouter")
    targets = check_builds(args.build)
    args.output.mkdir(parents=True, exist_ok=True)
    folder = Path(mkdtemp(prefix="benchmark-", dir=args.output))
    print(f"Benchmark: {folder}", flush=True)
    model = MODEL if args.openrouter else "scripted mock (offline pilot)"
    jobs = []
    for seed in args.seeds:
        batch = [(seed, mode, name, strategy) for mode in modes
                 for name in FAULTS for strategy in STRATEGIES]
        random.Random(seed).shuffle(batch)
        jobs.extend(batch)
    write(folder / "config.json", {
        "model": model, "count": args.count, "seconds": args.seconds, "calls": args.calls,
        "time_mode_max_executions": 100, "count_mode_timeout_s": 300,
        "target_timeout_s": 2, "output_limit": 4096, "checkpoint_count": 12,
        "corpus_hex": [item.hex() for item in CORPUS],
        "order": jobs, "python": platform.python_version(), "platform": platform.platform(),
        "langgraph": version("langgraph"), "builds": {k: v[1] for k, v in targets.items()},
        "sources": {p.name: binary_hash(p) for p in Path(__file__).parent.glob("*.py")},
    })
    rows = []
    for i, (seed, mode, name, strategy) in enumerate(jobs, 1):
        row = trial(folder / f"trial-{i:04d}", *targets[name], strategy, seed, mode, args)
        rows.append(row)
        report(folder, rows, model)
        if row["stop"] in ("provider_error", "model_timeout", "harness_error"):
            parser.exit(2, f"Stopped after {row['stop']}. Partial report in {folder}\n")
    print(f"Completed {len(rows)} trials. Report: {folder / 'report.md'}")


if __name__ == "__main__":
    main()
