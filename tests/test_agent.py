"""Run with python -m unittest discover -s tests -p test_agent.py after building."""

import os
import tempfile
import unittest
from pathlib import Path

from embeddedfuzz.agent import decode, run


class AgentTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.output = Path(temp.name)
        self.target = Path("build") / ("fault-2.exe" if os.name == "nt" else "fault-2")

    def test_feedback_and_control(self):
        enabled = run(self.target, self.output, count=2)
        disabled = run(self.target, self.output, count=2, feedback=False)
        self.assertEqual(enabled["failures"], 1)
        self.assertEqual(disabled["failures"], 0)
        self.assertTrue(all(a["feedback"] is None for a in disabled["attempts"]))
        self.assertEqual(enabled["attempts"][1]["feedback"], "SUCCESS")

    def test_invalid_responses(self):
        for raw in ("[true]", "[256]", "[-1]", "[0.5]", "{}", "[0," * 257, "x" * 2049,
                    "[" + ",".join(["0"] * 257) + "]"):
            with self.assertRaises(ValueError):
                decode(raw)
        report = run(self.target, self.output, model=lambda *_: "invalid")
        self.assertEqual((report["stop"], report["calls"], report["executions"]),
                         ("retry_limit", 3, 0))

    def test_provider_error_and_last_call(self):
        replies = iter([None, "[]"])

        def model(*args):
            reply = next(replies)
            if reply is None:
                raise ConnectionError()
            return reply

        report = run(self.target, self.output, model=model, max_calls=2)
        self.assertEqual(report["stop"], "call_limit")
        self.assertEqual(report["executions"], 1)
        self.assertEqual(report["attempts"][0]["error"], "ConnectionError")


if __name__ == "__main__":
    unittest.main()
