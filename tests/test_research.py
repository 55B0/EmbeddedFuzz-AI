"""Integration checks with compiled C targets and an offline HTTP fixture."""

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from embeddedfuzz.agent import run
from embeddedfuzz.analysis import minimize, symptom
from embeddedfuzz.benchmark import check_builds
from embeddedfuzz.generators import frame
from embeddedfuzz.harness import execute
from embeddedfuzz.provider import MODEL, OpenRouter
from embeddedfuzz.replay import replay, save


class ResearchTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.builds = check_builds(Path("build"))

    def test_trace_and_replay(self):
        target, digest = self.builds["reference"]
        probes = [b"", bytes(6), frame(1, declared=1), frame(1, version=2),
                  frame(1), frame(1, b"x"), frame(2), frame(2, b"\x02"),
                  frame(2, b"\x00"), frame(3), frame(3, bytes(64)), frame(4)]
        for index, data in enumerate(probes):
            result = execute(target, data, trace=True)
            self.assertEqual(result.coverage, 1 << index)
            self.assertEqual(result.actual, result.expected)
            self.assertEqual(result.stderr, b"")
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "trace.json"
            save(path, result, digest)
            self.assertEqual(replay(path, target), 0)

    def test_reduce_and_group(self):
        target, _ = self.builds["fault-3"]
        large = execute(target, frame(1) + bytes(25))
        small, probes = minimize(target, large)
        self.assertEqual(len(small.request), 7)
        self.assertLessEqual(probes, 128)
        self.assertEqual(symptom(small), "trailing-data-ignored")
        self.assertEqual(symptom(small), symptom(execute(target, frame(3, b"abc") + b"x")))
        with self.assertRaises(ValueError):
            minimize(target, execute(target, frame(1)))

    @patch.dict(os.environ, {"OPENROUTER_API_KEY": "test-key-never-log"})
    @patch.object(OpenRouter, "ready", return_value=True)
    @patch("embeddedfuzz.provider.http.client.HTTPSConnection")
    def test_provider_and_blind_run(self, connection, ready):
        target, _ = self.builds["reference"]
        response = connection.return_value.getresponse.return_value
        response.status = 200
        response.read.return_value = json.dumps({
            "model": MODEL, "usage": {"total_tokens": 15},
            "choices": [{"message": {"content": "[69,70,1,1,0,0]"}}],
        }).encode()
        with tempfile.TemporaryDirectory() as temp:
            report = run(target, Path(temp), model=OpenRouter(1), feedback=False, count=2)
            self.assertEqual(report["executions"], 2)
            records = json.dumps(report["provider_requests"])
            self.assertNotIn("last_outcome", records)
            self.assertNotIn("test-key-never-log", records)
            self.assertEqual(report["provider_requests"][0]["usage"]["total_tokens"], 15)
            response.status = 429
            denied = run(target, Path(temp), model=OpenRouter(1), count=2)
            self.assertEqual(denied["stop"], "provider_error")
            self.assertEqual(denied["calls"], 1)
