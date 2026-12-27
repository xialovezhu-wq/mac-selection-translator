"""Synthetic framing checks. No dictionary or language pack is required."""
import json
import os
import select
import subprocess
import time
import unittest
from pathlib import Path

HELPER = Path(__file__).resolve().parent.parent / "build/dictionary-helper"
READY = b'{"ready":"word-session-v1"}\n'
BLANK = '{"text":"　"}'.encode("utf-8")


class WordSessionTests(unittest.TestCase):
    def run_session(self, body):
        result = subprocess.run([HELPER, "--word-session"], input=body, capture_output=True,
                                timeout=10, check=True)
        self.assertEqual(result.stderr, b"")
        self.assertTrue(result.stdout.startswith(READY))
        self.assertTrue(result.stdout.endswith(b"\n"))
        return [json.loads(line)["error"] for line in result.stdout[len(READY):].splitlines()]

    def read_line(self, pipe):
        # Wait for LF with the input writer still open. Never wait for EOF.
        limit = time.monotonic() + 5
        data = bytearray()
        while not data.endswith(b"\n"):
            self.assertTrue(select.select([pipe], [], [], max(0, limit - time.monotonic()))[0])
            chunk = os.read(pipe.fileno(), 4096)
            self.assertTrue(chunk)
            data.extend(chunk)
        return bytes(data)

    def test_handshake_and_fragmented_input_with_writer_open(self):
        with subprocess.Popen([HELPER, "--word-session"], stdin=subprocess.PIPE,
                              stdout=subprocess.PIPE, bufsize=0) as child:
            try:
                self.assertEqual(self.read_line(child.stdout), READY)
                # Split a multibyte UTF-8 scalar and withhold the frame delimiter.
                split = BLANK.index(b"\xe3") + 1
                child.stdin.write(BLANK[:split])
                self.assertFalse(select.select([child.stdout], [], [], 0.05)[0])
                child.stdin.write(BLANK[split:])
                self.assertFalse(select.select([child.stdout], [], [], 0.05)[0])
                child.stdin.write(b"\n")
                self.assertEqual(json.loads(self.read_line(child.stdout))["error"], "invalid_selection")
                self.assertIsNone(child.poll())
                child.stdin.close()
                self.assertEqual(child.wait(timeout=5), 0)
                self.assertEqual(child.stdout.read(), b"")
            finally:
                if child.poll() is None:
                    child.kill()

    def test_exact_byte_limit_and_oversized_frame_recovery(self):
        exact = BLANK.ljust(65536)
        stream = b"\n".join([exact, exact + b" ", exact + b" " * 1_000_000, BLANK, b""])
        self.assertEqual(self.run_session(stream), [
            "invalid_selection", "invalid_request", "invalid_request", "invalid_selection"
        ])

    def test_bad_frames_do_not_poison_the_next_request(self):
        self.assertEqual(self.run_session(b'\nnot-json\n\xff\n{}\n{"text":"\\n"}\n'), [
            "invalid_request", "invalid_request", "invalid_request", "invalid_request",
            "invalid_selection",
        ])

    def test_eof_never_commits_an_unterminated_frame(self):
        for body in (b"", BLANK, b"x" * 65537):
            with self.subTest(length=len(body)):
                self.assertEqual(self.run_session(body), [])

    def test_only_the_exact_switch_starts_a_session(self):
        for args in ([], ["--input-bytes", str(len(BLANK))],
                     ["--word-session", "extra"], ["--word-session", "--word-session"]):
            with self.subTest(args=args):
                result = subprocess.run([HELPER, *args], input=BLANK, capture_output=True,
                                        timeout=5, check=True)
                self.assertEqual(json.loads(result.stdout)["error"], "invalid_selection")
