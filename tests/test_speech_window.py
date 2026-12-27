"""Call the real settings entry with synthetic screens and no desktop framework."""
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


class SettingsWindowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.probe = Path(folder.name) / "settings-probe"
        subprocess.run(["xcrun", "swiftc", "-DHEADLESS_SPEECH_SETTINGS",
                        "-whole-module-optimization", "-parse-as-library",
                        "-target", os.uname().machine + "-apple-macosx15.0",
                        "src/SpeechSettings.swift", "src/SpeechWindowPlacement.swift",
                        "tests/SpeechWindowFixture.swift", "-o", cls.probe],
                       cwd=ROOT, check=True, timeout=90)
        linked = subprocess.check_output(["otool", "-L", cls.probe], text=True, timeout=10)
        if "AppKit.framework" in linked or "AVFoundation.framework" in linked:
            raise AssertionError("The settings probe must not link the desktop or voice service")

    def show(self, display):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "preferences.json"
            return json.loads(subprocess.check_output(
                [self.probe, "--settings", "--preferences", path, "--screen-id", str(display)],
                cwd=temp, timeout=5))

    def test_panel_is_placed_before_display(self):
        for display, frame in [(42, [-1446, 271, 620, 752]), (7, [24, 228, 620, 748]),
                               (99, [1944, -568, 552, 404])]:
            with self.subTest(display=display):
                self.assertEqual(self.show(display), {
                    "accepted": True,
                    "shown": [{"screen": display, "frame": frame, "nonactivating": True}],
                })

    def test_unavailable_or_virtual_screen_never_opens_a_panel(self):
        for display in (3, 404):
            with self.subTest(display=display):
                self.assertEqual(self.show(display), {"accepted": False, "shown": []})


if __name__ == "__main__":
    unittest.main()
