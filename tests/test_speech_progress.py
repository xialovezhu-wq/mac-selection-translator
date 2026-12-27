import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

HELPER = Path(__file__).resolve().parents[1] / "build/SpeechHelper.app/Contents/MacOS/SpeechHelper"


class SpeechProgressTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "progress.json"
        # Reject before voice discovery. This exercises the same event writer on any Mac.
        self.request = {"requestId": "full-pipe", "text": "sample", "language": "en-GB",
                        "rate": 185, "progressPath": str(self.path)}

    def render(self, *flags, stdout=subprocess.PIPE):
        return subprocess.run([str(HELPER), "--render", *flags], stdout=stdout, timeout=5,
                              input=json.dumps(self.request) + "\n", text=True)

    def test_progress_only_finishes_before_stdout_is_drained(self):
        read_fd, write_fd = os.pipe()
        self.addCleanup(os.close, read_fd)
        self.addCleanup(os.close, write_fd)
        os.set_blocking(write_fd, False)
        for size in (4096, 1):
            with self.assertRaises(BlockingIOError):
                while True:
                    os.write(write_fd, b"x" * size)
        os.set_blocking(write_fd, True)
        result = self.render("--progress-only", stdout=write_fd)
        self.assertEqual(result.returncode, 2)
        event = json.loads(self.path.read_text())
        self.assertEqual((event["requestId"], event["error"]), ("full-pipe", "invalidRate"))
        self.assertNotIn("text", event)

    def test_progress_write_failure_has_a_distinct_exit_without_stdout(self):
        self.request["progressPath"] = str(self.path / "missing-parent.json")
        result = self.render("--progress-only")
        self.assertEqual((result.returncode, result.stdout), (3, ""))

    def test_legacy_progress_path_keeps_stdout(self):
        result = self.render()
        self.assertEqual(result.returncode, 2)
        self.assertEqual(json.loads(result.stdout), json.loads(self.path.read_text()))
        self.assertEqual(json.loads(result.stdout)["error"], "invalidRate")
