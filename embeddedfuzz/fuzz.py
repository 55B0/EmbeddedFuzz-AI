"""Run one bounded conventional fuzzing strategy against a local C target."""

import argparse
import json
import platform
from collections import Counter
from itertools import islice
from pathlib import Path
from tempfile import mkdtemp

from .generators import CORPUS, candidates, mutations
from .harness import execute
from .replay import binary_hash, save


def run(target, strategy, seed, count, output):
    digest = binary_hash(target)
    output.mkdir(parents=True, exist_ok=True)
    directory = Path(mkdtemp(prefix=f"{target.stem}-{strategy}-", dir=output))
    print(f"Records: {directory}", flush=True)
    config = {"strategy": strategy, "seed": seed, "budget": count,
              "python": platform.python_version(), "generator_version": 1}
    seen = set()
    outcomes = Counter()
    failures = 0
    generated = 0
    pool = list(CORPUS)
    mask = 0
    guided = strategy == "guided"
    inputs = mutations(seed, pool) if guided else candidates(strategy, seed)
    for generated, request in enumerate(islice(inputs, count), 1):
        result = execute(target, request, trace=guided)
        if result.classification == "HARNESS_ERROR":
            print(result.stderr.decode(errors="replace"))
            break
        if guided:
            if result.coverage is None:
                raise ValueError("missing checkpoint trace, rebuild the C target")
            if result.coverage & ~mask:
                mask |= result.coverage
                if request and request not in pool:
                    pool.append(request)
        path = directory / f"case-{generated:04d}.json"
        save(path, result, digest, source=strategy,
             generation={**config, "index": generated})
        seen.add(request)
        outcomes[result.classification] += 1
        if result.classification not in ("SUCCESS", "EXPECTED_REJECTION"):
            failures += 1
            print(f"{result.classification}: {path}")

    executions = sum(outcomes.values())
    summary = {**config, "target": target.name, "sha256": digest,
               "generated": generated, "accepted": generated, "executions": executions,
               "launch_errors": generated - executions, "duplicates": executions - len(seen),
               "failing_cases": failures, "outcomes": dict(outcomes)}
    if guided:
        summary.update(checkpoints=mask.bit_count(), total_checkpoints=12,
                       retained_inputs=len(pool) - len(CORPUS))
    report = json.dumps(summary, indent=2)
    (directory / "summary.json").write_text(report + "\n", encoding="utf-8")
    print(report)
    if generated != executions:
        return 2
    return int(failures > 0)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--target", required=True, type=Path)
    parser.add_argument("--strategy", required=True,
                        choices=("random", "mutation", "boundary", "protocol", "guided"))
    parser.add_argument("--seed", type=int, default=0, help="Random and mutation only")
    parser.add_argument("--count", type=int, default=32, help="Maximum cases, 1 to 1000")
    parser.add_argument("--output", type=Path, default=Path("artifacts"))
    args = parser.parse_args()
    if not 1 <= args.count <= 1000:
        parser.error("--count must be between 1 and 1000")
    try:
        return run(**vars(args))
    except (OSError, ValueError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    raise SystemExit(main())
