"""Replay, group and shrink protocol failures from one local binary."""

import argparse
import json
from pathlib import Path
from tempfile import mkdtemp

from .harness import execute
from .oracle import expected_response
from .replay import binary_hash, load_record, observation, save


def symptom(result):
    """Recognize exact evaluator symptoms. A signature alone cannot establish cause."""
    data = result.request
    expected, actual = result.expected, result.actual
    if result.classification != "RESPONSE_MISMATCH":
        return result.classification
    if (data[:6] == b"EF\x01\x03\x40\x00" and len(data) == 70
            and actual == b"\x00\x3f\x00" + data[6:69]):
        return "echo-truncated"
    if (data[:6] == b"EF\x01\x02\x01\x00" and len(data) == 7 and data[6] > 1
            and actual == expected_response(data[:6] + bytes([data[6] & 1]))):
        return "sensor-alias"
    end = 6 + int.from_bytes(data[4:6], "little")
    if (6 <= end < len(data) <= 70 and expected == b"\x01\x00\x00"
            and actual != expected and actual == expected_response(data[:end])):
        return "trailing-data-ignored"
    return f"unclassified-{data[3:4].hex()}-{expected[:3].hex()}-{actual[:3].hex()}"


def confirm(target, result):
    return all(observation(execute(target, result.request, trace=result.coverage is not None))
               == observation(result) for _ in range(2))


def minimize(target, original, limit=128):
    """Greedy chunk deletion with a fixed execution budget."""
    signature = symptom(original)
    if original.classification != "RESPONSE_MISMATCH":
        raise ValueError("only deterministic response mismatches can be minimized")
    current = original
    width = max(1, len(current.request) // 2)
    probes = 0
    while width and probes < limit:
        start = 0
        while start < len(current.request) and probes < limit:
            data = current.request
            candidate = data[:start] + data[start + width:]
            check = execute(target, candidate, trace=original.coverage is not None)
            probes += 1
            if symptom(check) == signature:
                current = check
            else:
                start += width
        width //= 2
    if not confirm(target, current):
        raise ValueError("reduced case failed repeat verification")
    return current, probes


def analyze(target, source, output):
    paths = sorted(source.glob("case-*.json")) if source.is_dir() else [source]
    if not 1 <= len(paths) <= 1000:
        raise ValueError("select one to 1000 recorded cases")
    groups = {}
    unstable = []
    digest = binary_hash(target)
    for path in paths:
        record = load_record(path, target)
        saved = record["observation"]
        if saved.get("classification") in ("EXPECTED_REJECTION", "SUCCESS"):
            continue
        request = bytes.fromhex(record["request_hex"])
        result = execute(target, request, trace="coverage_mask" in record)
        if observation(result) != saved or not confirm(target, result):
            unstable.append(path.name)
            continue
        key = symptom(result)
        group = groups.setdefault(key, {"members": [], "sample": result})
        group["members"].append(path.name)
        if len(request) < len(group["sample"].request):
            group["sample"] = result

    output.mkdir(parents=True, exist_ok=True)
    folder = Path(mkdtemp(prefix="analysis-", dir=output))
    for index, group in enumerate(groups.values(), 1):
        sample = group.pop("sample")
        if sample.classification == "RESPONSE_MISMATCH":
            reduced, probes = minimize(target, sample)
            name = f"reduced-{index}.json"
            save(folder / name, reduced, digest, source="minimization")
            group.update(before=len(sample.request), after=len(reduced.request),
                         probes=probes, replay=name)
    report = {"sha256": digest, "source": str(source), "groups": groups,
              "unstable": unstable, "records": len(paths)}
    (folder / "groups.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(folder)
    print(json.dumps(report, indent=2))
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--target", required=True, type=Path)
    parser.add_argument("source", type=Path, help="Case JSON or one run directory")
    parser.add_argument("--output", type=Path, default=Path("artifacts"))
    args = parser.parse_args()
    try:
        analyze(**vars(args))
    except (OSError, ValueError, RecursionError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
