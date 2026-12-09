"""Bounded LangGraph experiment with a scripted or hosted proposal model."""

import argparse
import json
import time
from pathlib import Path
from queue import Empty, Queue
from tempfile import mkdtemp
from threading import Thread
from typing import TypedDict

from langgraph.graph import END, START, StateGraph

from .generators import frame
from .harness import execute
from .provider import OpenRouter
from .replay import binary_hash, save


class State(TypedDict):
    calls: int
    executions: int
    failures: int
    retries: int
    feedback: str | None
    request: bytes | None
    stop: str


def mock_model(index, feedback):
    """Illustrate a feedback decision using only public protocol rules."""
    if feedback:
        feedback = feedback.split()[0]
    if index == 0:
        request = frame(2, b"\x00")
    elif index == 1 and feedback == "SUCCESS":
        request = frame(2, b"\x02")
    elif feedback == "RESPONSE_MISMATCH":
        request = frame(2, b"\x03")
    else:
        request = frame(3, bytes(index % 66))
    return json.dumps(list(request))


def decode(raw):
    if not isinstance(raw, str) or len(raw) > 2048:
        raise ValueError("invalid response size or type")
    values = json.loads(raw)
    if not isinstance(values, list) or len(values) > 256:
        raise ValueError("expected at most 256 bytes")
    if any(type(value) is not int or not 0 <= value <= 255 for value in values):
        raise ValueError("invalid byte")
    return bytes(values)


def propose_with_timeout(model, index, feedback, seconds):
    replies = Queue(maxsize=1)

    def call():
        try:
            replies.put((model(index, feedback), None))
        except Exception as error:
            replies.put((None, type(error).__name__))

    Thread(target=call, daemon=True).start()
    return replies.get(timeout=seconds)


def run(target, directory, *, count=4, max_calls=8, feedback=True,
        model=mock_model, seconds=30, trace=False, coverage_feedback=False,
        dispatch=None, deadline=None):
    if not (1 <= count <= 100 and 1 <= max_calls <= 200 and 0 < seconds <= 300):
        raise ValueError("count must be 1–100, calls 1–200 and seconds in (0, 300]")
    digest = binary_hash(target)
    directory.mkdir(parents=True, exist_ok=True)
    folder = Path(mkdtemp(prefix="agent-", dir=directory))
    print(f"Records: {folder}")
    if deadline is None:
        deadline = time.monotonic() + seconds
    hosted = isinstance(model, OpenRouter)
    config = {"feedback": feedback, "count": count, "max_calls": max_calls,
              "seconds": seconds, "coverage_feedback": coverage_feedback and feedback,
              "model": "scripted" if model is mock_model else type(model).__name__}
    attempts = []

    def propose(state):
        if hosted and not model.ready(deadline):
            return {"stop": "deadline"}
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return {"stop": "deadline"}
        index = state["executions"]
        observation = state["feedback"] if feedback else None
        attempt = {"index": index, "feedback": observation}
        attempts.append(attempt)
        update = {"calls": state["calls"] + 1, "request": None}
        try:
            raw, error = propose_with_timeout(model, index, observation,
                                              min(20 if hosted else 5, remaining))
        except Empty:
            attempt["error"] = "timeout"
            return {**update, "stop": "model_timeout"}
        if error:
            attempt["error"] = error
            if hosted:
                update["stop"] = "provider_error"
        else:
            try:
                update["request"] = decode(raw)
                attempt["response"] = raw
            except (ValueError, RecursionError):
                attempt["error"] = "invalid_response"
        if "error" in attempt:
            update["retries"] = state["retries"] + 1
            if update["retries"] > 2:
                update["stop"] = "retry_limit"
        return update

    def test(state):
        if time.monotonic() >= deadline:
            return {"stop": "deadline"}
        if dispatch is None:
            result = execute(target, state["request"], trace=trace or coverage_feedback)
        else:
            result = dispatch(state["request"])
            if result is None:
                return {"stop": "deadline"}
        if result.classification == "HARNESS_ERROR":
            return {"stop": "harness_error"}
        number = state["executions"] + 1
        if dispatch is None:
            save(folder / f"case-{number:04d}.json", result, digest,
                 source="langgraph", generation={**config, "call": state["calls"]})
            print(f"{number}: {result.request.hex(' ')} -> {result.classification}")
        observation = result.classification
        if coverage_feedback and feedback:
            if result.coverage is None:
                raise ValueError("rebuild C targets with checkpoint support")
            observation += f" checkpoint={result.coverage.bit_length() - 1}"
        failed = result.classification not in ("SUCCESS", "EXPECTED_REJECTION")
        return {"executions": number, "retries": 0, "request": None,
                "feedback": observation if feedback else None,
                "failures": state["failures"] + int(failed)}

    def route(state):
        if state["stop"] or state["executions"] >= count:
            return END
        if state["request"] is not None:
            return "test"
        return END if state["calls"] >= max_calls else "propose"

    graph = StateGraph(State)
    graph.add_node("propose", propose)
    graph.add_node("test", test)
    graph.add_edge(START, "propose")
    for node in ("propose", "test"):
        graph.add_conditional_edges(node, route)
    initial = State(calls=0, executions=0, failures=0, retries=0,
                    feedback=None, request=None, stop="")
    final = graph.compile().invoke(initial, {"recursion_limit": 2 * max_calls + 2})
    stop = final["stop"] or ("complete" if final["executions"] == count else "call_limit")
    summary = {**config, "stop": stop, "calls": final["calls"],
               "executions": final["executions"], "failures": final["failures"],
               "attempts": attempts}
    if hosted:
        summary["provider_requests"] = model.requests
    (folder / "summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(f"Stopped: {stop}, {final['calls']} calls, {final['executions']} executions")
    return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--target", required=True, type=Path)
    parser.add_argument("--count", type=int, default=4)
    parser.add_argument("--max-calls", type=int, default=8)
    parser.add_argument("--no-feedback", action="store_true")
    parser.add_argument("--openrouter", action="store_true", help="Use the hosted free model")
    parser.add_argument("--coverage-feedback", action="store_true")
    args = parser.parse_args()
    try:
        model = mock_model
        if args.openrouter:
            if args.max_calls > 20:
                parser.error("hosted mode allows at most 20 calls per invocation")
            model = OpenRouter(seed=0)
        report = run(args.target, Path("artifacts"), count=args.count,
                     max_calls=args.max_calls, feedback=not args.no_feedback,
                     coverage_feedback=args.coverage_feedback, model=model)
    except (OSError, ValueError) as error:
        parser.error(str(error))
    if report["stop"] != "complete":
        return 2
    return int(report["failures"] > 0)


if __name__ == "__main__":
    raise SystemExit(main())
