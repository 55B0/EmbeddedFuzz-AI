"""Save one diagnostic case and confirm its behavior in fresh processes."""

import hashlib
import json
from pathlib import Path

from .harness import Result, execute


def binary_hash(target: Path) -> str:
    digest = hashlib.sha256()
    with target.open("rb") as binary:
        for block in iter(lambda: binary.read(65536), b""):
            digest.update(block)
    return digest.hexdigest()


def observation(result: Result) -> dict:
    return {
        "expected_hex": result.expected.hex(),
        "actual_hex": result.actual.hex(),
        "stderr_hex": result.stderr.hex(),
        "exit_code": result.exit_code,
        "classification": result.classification,
    }


def save(path: Path, result: Result, digest: str, *, source="manual", generation=None) -> None:
    record = {
        "version": 1,
        "source": source,
        "target": Path(result.target).name,
        "sha256": digest,
        "request_hex": result.request.hex(),
        "elapsed_ms": result.elapsed_ms,
        "limits": {"timeout": result.timeout, "output_limit": result.output_limit},
        "observation": observation(result),
    }
    if generation is not None:
        record["generation"] = generation
    if result.coverage is not None:
        record["coverage_mask"] = result.coverage
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("x", encoding="utf-8") as output:
        json.dump(record, output, indent=2)
        output.write("\n")


def load_record(path: Path, target: Path) -> dict:
    with path.open("rb") as source:
        data = source.read(65537)
    if len(data) > 65536:
        raise ValueError("record exceeds 64 KiB")
    record = json.loads(data)
    if not isinstance(record, dict) or record.get("version") != 1:
        raise ValueError("unsupported record format")
    if record.get("sha256") != binary_hash(target):
        raise ValueError("target hash differs from the recorded executable")
    if record.get("limits") != {"timeout": 2.0, "output_limit": 4096}:
        raise ValueError("unsupported execution limits")
    if not isinstance(record.get("request_hex"), str) or not isinstance(
        record.get("observation"), dict
    ):
        raise ValueError("missing request or observation")
    if len(bytes.fromhex(record["request_hex"])) > 256:
        raise ValueError("record exceeds the request limit")
    return record


def replay(path: Path, target: Path) -> int:
    record = load_record(path, target)
    request = bytes.fromhex(record["request_hex"])
    matched = True
    for attempt in (1, 2):
        result = execute(target, request, trace="coverage_mask" in record, **record["limits"])
        if result.classification == "HARNESS_ERROR":
            raise ValueError(result.stderr.decode(errors="replace"))
        same = observation(result) == record["observation"]
        matched &= same
        print(f"Replay {attempt}: {result.classification} ({'match' if same else 'changed'})")
    return 0 if matched else 1
