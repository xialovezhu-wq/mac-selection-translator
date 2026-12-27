"""Driver checks. Never launch Codex or require a login."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from run import env, identity, outside_checkout, retain, status, trial


class DriverChecks(unittest.TestCase):
    @patch("run.subprocess.Popen")
    def test_only_stream_tools_request_a_fixed_boolean_shape(self, popen):
        popen.return_value.communicate.return_value = ('{"type":"turn.completed"}', '')
        popen.return_value.returncode = 0
        with TemporaryDirectory() as folder:
            for case, profile, seed in [("stream", "tools", 18), ("stream", "tools", 19),
                                        ("stream", "guide", 19), ("stream", "base", 18),
                                        ("timeout", "tools", 19)]:
                with patch("builtins.print"):
                    result = trial(Path(folder), "mock", "mock", 30, (case, seed, profile))
                args = popen.call_args.args[0]
                self.assertFalse(result["passed"])  # A shape without execution evidence earns no credit.
                if (case, profile) != ("stream", "tools"):
                    self.assertNotIn("--output-schema", args)
                    self.assertIsNone(result["output_schema"])
                    continue
                path = Path(args[args.index("--output-schema") + 1])
                self.assertEqual(path.name, result["output_schema"])
                self.assertEqual(json.loads(path.read_bytes()), {
                    "type": "object", "additionalProperties": False,
                    "required": ["run", "replies_before_eof"],
                    "properties": {"run": {"type": "string"},
                                   "replies_before_eof": {"type": "boolean"}},
                })

    def test_refuse_repo_and_linked_worktrees(self):
        with TemporaryDirectory() as folder:
            root = Path(folder).resolve()
            dest = root/"nested"/"results"
            self.assertEqual(outside_checkout(dest), dest)
            repo = root/".git"
            repo.write_text("gitdir: synthetic")
            with self.assertRaises(ValueError):
                outside_checkout(dest)
            repo.unlink()
            repo.mkdir()
            with self.assertRaises(ValueError):
                outside_checkout(dest)

    def test_keep_failed_or_incomplete_executions_separate(self):
        final = {"type": "turn.completed", "usage": {"input_tokens": 5}}
        self.assertEqual(status([final], 0, False), (True, [], final["usage"]))
        for items, code, timeout in [([], 0, False), ([final, final], 0, False),
                ([{"type": "turn.failed"}, final], 0, False), ([final], 1, False),
                ([final], 0, True), ([{"type": "error"}, final], 0, False)]:
            self.assertFalse(status(items, code, timeout)[0])

    def test_summary_omits_traces_and_responses(self):
        event = {"type": "item.completed", "item": {"type": "command_execution",
                 "command": "private", "status": "failed", "aggregated_output": "x"*24577}}
        result = dict(passed=False, response={"answer": "private"}, expected={"unknown": True})
        summary = result.copy()
        retain(summary, [event], Path("/fixture"), False)
        self.assertEqual(summary, {"passed": False})
        retain(result, [event], Path("/fixture"), True)
        self.assertTrue(result["trace_clipped"])
        self.assertEqual(result["trace"][0]["status"], "failed")
        self.assertEqual(len(result["trace"][0]["aggregated_output"]), 24576)
        self.assertEqual(json.loads(result["response"]), {"answer": "private"})

    @patch("run.subprocess.check_output", return_value="synthetic")
    @patch("run.subprocess.run")
    def test_auth_fails_closed(self, login, version):
        with patch.dict("os.environ", {"OPENAI_API_KEY": "test-only", "OTHER": "private"}):
            self.assertNotIn("OPENAI_API_KEY", env())
            login.return_value.returncode = 0
            login.return_value.stdout = "Logged in using an API key"
            login.return_value.stderr = ""
            with self.assertRaises(SystemExit):
                identity()
            self.assertNotIn("OPENAI_API_KEY", login.call_args.kwargs["env"])
            self.assertNotIn("OTHER", version.call_args.kwargs["env"])
            login.return_value.stdout = "Logged in using ChatGPT"
            self.assertEqual(identity(), "synthetic")

    def test_active_event_source(self):
        import subprocess
        import sys
        script = Path(__file__).resolve().parent / "profiles/tools/check.py"
        with TemporaryDirectory() as folder:
            root = Path(folder)
            (root/"events").write_text('{"id":"r2"}\n{"id":"r"}\n')
            target = root/"current"
            target.write_text("r")
            cmd = [sys.executable, "-IBS", script, "events", "events", "--id-file", "current"]
            message = subprocess.check_output(cmd, text=True, cwd=root, timeout=5).splitlines()
            self.assertEqual(len(message), 2)
            self.assertEqual(message[0], "r")
            self.assertEqual(json.loads(message[1]), {"file":"events","line":2,"event":{"id":"r"}})
            target.write_text("r\nr2")
            self.assertNotEqual(subprocess.run(cmd, cwd=root, capture_output=True, timeout=5).returncode, 0)

    def test_report_keeps_missing_and_rejects_duplicate_trials(self):
        from summarize import summarize
        with TemporaryDirectory() as folder:
            root = Path(folder)
            jobs = [["paths",1,"tools"], ["paths",2,"tools"]]
            (root/"plan.json").write_text(json.dumps(dict(jobs=jobs, model="test", cli="local")))
            trial = dict(case="paths", seed=1, profile="tools", valid=False, passed=False,
                         model_requested="test", cli="local")
            (root/"one.json").write_text(json.dumps(trial))
            data = summarize(root)
            self.assertEqual(data["missing"], [tuple(jobs[1])])
            self.assertEqual(data["profiles"]["tools"]["valid"], 0)
            (root/"duplicate.json").write_text(json.dumps(trial))
            with self.assertRaises(ValueError):
                summarize(root)
