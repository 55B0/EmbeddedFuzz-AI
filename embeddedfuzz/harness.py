"""Bounded execution of one local, single-process protocol target per request."""

import subprocess
from threading import Thread
import math
import os
import time
from dataclasses import dataclass
from pathlib import Path

from .oracle import expected_response


@dataclass(frozen=True)
class Result:
    target: str
    request: bytes
    expected: bytes
    actual: bytes
    stderr: bytes
    exit_code: int | None
    elapsed_ms: float
    classification: str
    timeout: float
    output_limit: int
    coverage: int | None = None


def execute(target: Path, request: bytes, *, timeout=2.0, output_limit=4096, trace=False,
            deadline=None):
    if len(request) > 256:
        raise ValueError("Request exceeds the 256-byte harness limit")
    if not math.isfinite(timeout) or timeout <= 0 or output_limit < 1:
        raise ValueError("Execution limits must be positive and finite")

    expected = expected_response(request)
    started = time.perf_counter()
    stdout, stderr = bytearray(), bytearray()
    exit_code = None
    failure = None

    try:
        command = [str(target.resolve())]
        if trace:
            command.append("--trace")
        process = subprocess.Popen(
            command, stdin=subprocess.PIPE,
            env={k: v for k, v in os.environ.items() if k.upper() != "OPENROUTER_API_KEY"},
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, bufsize=0,
        )
    except OSError as error:
        failure = "HARNESS_ERROR"
        stderr.extend(str(error).encode()[:output_limit])
    else:
        # Keep one extra byte per stream to distinguish exact fits from overflow.
        def reader(stream, buffer):
            with stream:
                while len(buffer) <= output_limit:
                    chunk = stream.read(min(4096, output_limit + 1 - len(buffer)))
                    if not chunk:
                        return
                    buffer.extend(chunk)
                process.kill()

        readers = [Thread(target=reader, args=(process.stdout, stdout)),
                   Thread(target=reader, args=(process.stderr, stderr))]
        for thread in readers:
            thread.start()
        try:
            with process.stdin:
                process.stdin.write(request)
        except BrokenPipeError:
            pass
        try:
            wait = timeout if deadline is None else min(timeout, max(0, deadline - time.monotonic()))
            exit_code = process.wait(timeout=wait)
        except subprocess.TimeoutExpired:
            failure = "RUN_DEADLINE" if wait < timeout else "TIMEOUT"
            process.kill()
            exit_code = process.wait()
        for thread in readers:
            thread.join()
        if max(len(stdout), len(stderr)) > output_limit:
            failure = "OUTPUT_LIMIT"
            del stdout[output_limit:]
            del stderr[output_limit:]

    coverage = None
    if trace and stderr.startswith(b"EF1:"):
        marker, newline, rest = stderr.partition(b"\n")
        marker = marker.removesuffix(b"\r")
        if newline and len(marker) == 7 and all(c in b"0123456789abcdef" for c in marker[4:]):
            coverage = int(marker[4:], 16)
            stderr = rest
    if failure:
        classification = failure
    elif exit_code == 1:
        classification = "IO_ERROR"
    elif exit_code:
        classification = "CRASH" if exit_code < 0 or exit_code >= 0xC0000000 else "EXIT_ERROR"
    elif stdout != expected:
        classification = "RESPONSE_MISMATCH"
    else:
        classification = "EXPECTED_REJECTION" if expected[0] else "SUCCESS"
    return Result(str(target), request, expected, bytes(stdout), bytes(stderr),
                  exit_code, (time.perf_counter() - started) * 1000, classification,
                  timeout, output_limit, coverage)
