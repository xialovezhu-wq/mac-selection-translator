import json
import subprocess
import unittest
from pathlib import Path

HELPER = Path(__file__).resolve().parent.parent / "build/dictionary-helper"
# A valid request with a blank selection reaches validation without a dictionary.
FRAME = '{"text":"\u3000"}'.encode("utf-8")


class DictionaryInputTests(unittest.TestCase):
    def test_complete_frame_replies_with_writer_still_open(self):
        with subprocess.Popen([HELPER, "--input-bytes", str(len(FRAME))],
                              stdin=subprocess.PIPE, stdout=subprocess.PIPE) as child:
            try:
                child.stdin.write(FRAME)
                child.stdin.flush()
                self.assertEqual(child.wait(timeout=5), 0)
                self.assertEqual(json.load(child.stdout)["error"], "invalid_selection")
            finally:
                if child.poll() is None:
                    child.kill()

    def response_error(self, payload, *args):
        result = subprocess.run([HELPER, *args], input=payload, stdout=subprocess.PIPE,
                                check=True, timeout=5)
        return json.loads(result.stdout)["error"]

    def test_invalid_length_or_incomplete_frame(self):
        size = str(len(FRAME))
        for args in [(), ("0",), ("-1",), ("65537",), ("no",), (size, "--input-bytes", size),
                     (str(len(FRAME.decode())),), (str(len(FRAME) + 1),)]:
            with self.subTest(args=args):
                self.assertEqual(self.response_error(FRAME, "--input-bytes", *args), "invalid_request")

    def test_legacy_multiline_and_size_boundary(self):
        full = b'{\n"text": ""\n}'.ljust(65536)
        self.assertEqual(self.response_error(full), "invalid_selection")
        self.assertEqual(self.response_error(full, "--input-bytes", "65536"), "invalid_selection")
        self.assertEqual(self.response_error(full + b" "), "invalid_request")
