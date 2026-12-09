"""Run a small diagnostic suite or a single hexadecimal request."""

import argparse
import os
from pathlib import Path

from .harness import execute
from .oracle import describe


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--target", type=Path, help="Run only this executable")
    parser.add_argument("--hex", type=bytes.fromhex, help="One request in hex")
    args = parser.parse_args()
    suffix = ".exe" if os.name == "nt" else ""
    targets = [Path("build") / (name + suffix)
               for name in ("reference", "fault-1", "fault-2", "fault-3")]
    cases = {
        "PING": bytes.fromhex("45 46 01 01 00 00"),
        "missing sensor byte": bytes.fromhex("45 46 01 02 01 00"),
        "ECHO at 64 bytes": bytes.fromhex("45 46 01 03 40 00") + bytes(range(64)),
        "sensor ID 255": bytes.fromhex("45 46 01 02 01 00 ff"),
        "PING with trailing byte": bytes.fromhex("45 46 01 01 00 00 aa"),
    }
    if args.hex is not None:
        if len(args.hex) > 256:
            parser.error("maximum request size is 256 bytes")
        cases = {"custom": args.hex}

    status = 0
    for target in [args.target] if args.target else targets:
        print(target)
        for name, request in cases.items():
            result = execute(target, request)
            print(f"  {name}: {result.classification} ({result.elapsed_ms:.1f} ms)")
            if result.classification == "HARNESS_ERROR":
                print("   ", result.stderr.decode(errors="replace"))
                status = 2
                break
            if result.classification not in ("SUCCESS", "EXPECTED_REJECTION"):
                status = max(status, 1)
            if result.classification == "RESPONSE_MISMATCH" or args.hex is not None:
                print("    expected", describe(result.expected), result.expected.hex(" "))
                print("    received", describe(result.actual), result.actual.hex(" "))
            if result.stderr:
                print("    stderr", repr(result.stderr))
    return status


if __name__ == "__main__":
    raise SystemExit(main())
