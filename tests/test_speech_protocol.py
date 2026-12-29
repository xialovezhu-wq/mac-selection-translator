import json
import os
import select
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
HELPER = ROOT / "build/SpeechHelper.app/Contents/MacOS/SpeechHelper"


class SpeechProtocolTests(unittest.TestCase):
    def render_with_open_stdin(self, language, voice=None):
        # A previous render can change the next request's installed voices.
        catalog = json.loads(subprocess.check_output([str(HELPER), "--catalog"], text=True, timeout=10))
        installed = next((v for v in catalog if v["language"] == language and v["recommended"]), None)
        if not installed:
            self.skipTest("No installed reading voice for " + language)
        with tempfile.TemporaryDirectory() as directory:
            request = {"requestId": "protocol-fixture", "text": "children went responses",
                       "language": language, "voiceIdentifier": voice or installed["identifier"], "rate": 0.5,
                       "outputPath": str(Path(directory) / "sample.wav")}
            with subprocess.Popen([str(HELPER), "--render"], stdin=subprocess.PIPE,
                                  stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True) as process:
                try:
                    process.stdin.write(json.dumps(request) + "\n")
                    process.stdin.flush()
                    # Keep stdin open until exit, just like Hammerspoon. Read whole
                    # events with a deadline even if a broken helper sends half a line.
                    data = bytearray()
                    started = time.monotonic()
                    while True:
                        remaining = (20 if b"\n" in data else 5) - (time.monotonic() - started)
                        self.assertTrue(remaining > 0 and select.select([process.stdout], [], [], remaining)[0],
                                        "Timed out waiting for speech events")
                        chunk = os.read(process.stdout.fileno(), 65536)
                        if not chunk:
                            break
                        data.extend(chunk)
                        self.assertLessEqual(len(data), 65536, "Excess speech metadata")
                    code = process.wait(timeout=2)
                finally:
                    if process.poll() is None:
                        process.kill()
            collected = [json.loads(line) for line in data.splitlines()]
            # Preserve a useful failure code without logging the selection or the full voice record.
            self.assertEqual(code, 0, [(event.get("event"), event.get("error")) for event in collected])
            self.assertIn([event["event"] for event in collected],
                          (["resolved", "finished"], ["resolved", "started", "finished"]))
            first = collected[0]
            self.assertEqual(first["voice"]["language"], language)
            self.assertEqual(first["requestedVoice"], request["voiceIdentifier"])
            if voice is None:
                self.assertIsNone(first.get("fallbackReason"))
                self.assertEqual(first["voice"]["identifier"], installed["identifier"])
            self.assertGreater(collected[-1]["frames"], 0)
            audio = Path(request["outputPath"])
            self.assertGreater(audio.stat().st_size, 1000)
            with audio.open("rb") as stream:
                header = stream.read(12)
            self.assertEqual((header[:4], header[8:]), (b"RIFF", b"WAVE"))
            for event in collected:
                self.assertEqual(event.get("requestId"), request["requestId"])
                self.assertNotIn("text", event)
                self.assertNotIn(request["text"], json.dumps(event))
            return first

    def test_streaming_input_starts_without_waiting_for_eof(self):
        result = self.render_with_open_stdin("en-GB")
        self.assertEqual(result["rate"], .5)

    def test_missing_voice_reports_same_accent_fallback(self):
        result = self.render_with_open_stdin("en-GB", "com.apple.missing.test-fixture")
        self.assertTrue(result["fallbackReason"])
        self.assertTrue(result["voice"]["identifier"])
        self.assertNotEqual(result["voice"]["identifier"], "com.apple.missing.test-fixture")
        self.assertEqual(result["requestedVoice"], "com.apple.missing.test-fixture")

    def test_american_voice_is_instantiated_in_its_own_accent(self):
        self.render_with_open_stdin("en-US")

    def test_legacy_wpm_is_rejected_instead_of_becoming_av_rate(self):
        request = {"requestId": "bad-rate", "text": "responses", "language": "en-GB", "rate": 185}
        result = subprocess.run([str(HELPER), "--speak"], input=json.dumps(request)+"\n",
                                text=True, capture_output=True, timeout=5)
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(json.loads(result.stdout)["error"], "invalidRate")


if __name__ == "__main__":
    unittest.main()
