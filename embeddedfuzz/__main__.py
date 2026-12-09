"""Run a small diagnostic suite or a single hexadecimal request."""

import argparse
import os
from pathlib import Path

from .harness import execute
from .oracle import describe
from .replay import binary_hash, replay, save


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--target", type=Path, help="Run only this executable")
    parser.add_argument("--hex", type=bytes.fromhex, help="One request in hex")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--save", type=Path, help="Record a single --hex request to a new JSON file")
    mode.add_argument("--replay", type=Path, help="Verify a saved case twice with --target")
    args = parser.parse_args()
    if args.replay:
        if not args.target or args.hex is not None:
            parser.error("--replay requires --target and uses the saved request")
        try:
            return replay(args.replay, args.target)
        except (OSError, ValueError, RecursionError) as error:
            parser.error(str(error))
    if args.save:
        if not args.target or args.hex is None:
            parser.error("--save requires --target and --hex")
        try:
            digest = binary_hash(args.target)
        except OSError as error:
            parser.error(str(error))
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
            if args.save:
                try:
                    save(args.save, result, digest)
                except OSError as error:
                    parser.error(str(error))
                print("    saved", args.save)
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
