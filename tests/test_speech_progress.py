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

    def render(self, *flags, stdout=subprocess.PIPE, timeout=5):
        return subprocess.run([str(HELPER), "--render", *flags], stdout=stdout, timeout=timeout,
                              input=json.dumps(self.request) + "\n", text=True)

    def full_output(self):
        read_fd, write_fd = os.pipe()
        self.addCleanup(os.close, read_fd)
        self.addCleanup(os.close, write_fd)
        os.set_blocking(write_fd, False)
        for size in (4096, 1):
            with self.assertRaises(BlockingIOError):
                while True:
                    os.write(write_fd, b"x" * size)
        os.set_blocking(write_fd, True)
        return write_fd

    def test_progress_only_finishes_before_stdout_is_drained(self):
        result = self.render("--progress-only", stdout=self.full_output())
        self.assertEqual(result.returncode, 2)
        event = json.loads(self.path.read_text())
        self.assertEqual((event["requestId"], event["error"]), ("full-pipe", "invalidRate"))
        self.assertNotIn("text", event)

    def test_valid_render_and_next_request_do_not_wait_for_stdout(self):
        catalog = json.loads(subprocess.check_output([HELPER, "--catalog"], timeout=10))
        voice = next((v for v in catalog if v["language"] == "en-GB" and v["recommended"]), None)
        if not voice:
            self.skipTest("No recommended British voice installed")
        output = self.path.with_suffix(".wav")
        self.request.update(voiceIdentifier=voice["identifier"], outputPath=str(output), rate=0.5)
        writer = self.full_output()
        self.render("--progress-only", stdout=writer, timeout=20).check_returncode()
        event = json.loads(self.path.read_text())
        self.assertEqual((event["requestId"], event["event"]), ("full-pipe", "finished"))
        self.assertEqual(event["requestedVoice"], voice["identifier"])
        self.assertEqual(event["voice"]["language"], self.request["language"])
        self.assertEqual(event["voice"]["identifier"], voice["identifier"])
        self.assertIsNone(event.get("fallbackReason"))
        self.assertGreater(event["frames"], 0)
        self.assertGreater(output.stat().st_size, 1000)
        self.request.update(requestId="next", rate=185)
        self.assertEqual(self.render("--progress-only", stdout=writer).returncode, 2)
        next_event = json.loads(self.path.read_text())
        self.assertEqual((next_event["requestId"], next_event["error"]), ("next", "invalidRate"))

    def test_progress_write_failure_has_a_distinct_exit_without_stdout(self):
        self.request["progressPath"] = str(self.path / "missing-parent.json")
        result = self.render("--progress-only")
        self.assertEqual((result.returncode, result.stdout), (3, ""))

    def test_legacy_progress_path_keeps_stdout(self):
        result = self.render()
        self.assertEqual(result.returncode, 2)
        self.assertEqual(json.loads(result.stdout), json.loads(self.path.read_text()))
        self.assertEqual(json.loads(result.stdout)["error"], "invalidRate")
