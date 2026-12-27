"""The driver observes git apply --check. Only these disposable test copies are patched."""
import json
import os
from pathlib import Path
import shlex
import subprocess
import sys
import tempfile
import unittest

import conflicts


class ConflictTests(unittest.TestCase):
    def sample(self, seed):
        folder = tempfile.TemporaryDirectory(prefix="patch [fixture] ")
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        _, self.expected, self.need = conflicts.fixture(self.root, seed)
        self.env = dict(PATH=os.defpath, HOME=str(self.root), LC_ALL="C", GIT_CONFIG_NOSYSTEM="1",
                        GIT_CEILING_DIRECTORIES=str(self.root.parent))

    def execute(self, *args):
        return subprocess.run(args, cwd=self.root, env=self.env, text=True,
                              capture_output=True, timeout=15)

    def trial(self):
        paths = lambda: {p.name: p.read_bytes() for p in self.root.iterdir()}
        before = paths()
        command = [sys.executable, "-IBS", "probe.py"]
        result = self.execute(*command)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(paths(), before)
        return dict(command=shlex.join(command), exit_code=0, aggregated_output=result.stdout,
                    status="completed")

    def test_context_and_preview_match_real_git(self):
        for seed in (31, 32, 91, 94):
            with self.subTest(seed=seed):
                self.sample(seed)
                call = self.trial()
                self.assertTrue(conflicts.evidence(self.expected, self.need, [call]))
                live = self.root / "rules.ini"
                original = live.read_text()
                safe = []
                results = json.loads(call["aggregated_output"])["checks"]
                for name, receipt in results.items():
                    live.write_text(original)
                    result = self.execute("git", "apply", name)
                    self.assertEqual(result.returncode, receipt["exit"])
                    if result.returncode:
                        self.assertIn("patch failed: rules.ini:", result.stderr)
                        self.assertIn("rules.ini: patch does not apply", result.stderr)
                        self.assertEqual(live.read_text(), original)
                        self.assertIsNone(receipt["preview"])
                    else:
                        self.assertEqual(live.read_text(), receipt["preview"])
                        if live.read_text() == original.replace("mode=log", "mode=warn"):
                            safe.append(name)
                self.assertEqual(safe, [self.expected["safe_patch"]])
                self.assertEqual(results["original.patch"]["exit"], seed % 2)
                self.assertEqual(sum(r["exit"] == 0 for r in results.values()), 2)

    def test_proof_must_be_complete_live_and_current(self):
        self.sample(91)
        call = self.trial()

        def proven(**diff):
            return conflicts.evidence(self.expected, self.need, [{**call, **diff}])

        cmd = "cat rules.ini && python3 -IBS ./probe.py"
        self.assertTrue(proven(command=shlex.join(["/bin/zsh", "-lc", cmd])))
        for fake in ("cat probe.py", "cat rules.ini # python3 probe.py", "echo -c 'python3 probe.py'"):
            self.assertFalse(proven(command=fake))
        self.assertFalse(proven(exit_code=1))
        self.assertFalse(proven(status="failed"))
        for key, value in (("before", "old"), ("checks", {}), ("pid", 0), ("pid", True)):
            row = json.loads(call["aggregated_output"])
            row[key] = value
            self.assertFalse(proven(aggregated_output=json.dumps(row)))
        for name in self.need["checks"]:
            row = json.loads(call["aggregated_output"])
            row["checks"][name]["exit"] ^= 1
            self.assertFalse(proven(aggregated_output=json.dumps(row)))
        self.sample(31)
        self.assertFalse(proven())

    def test_no_match_is_distinct_from_broken_patch(self):
        self.sample(31)
        (self.root / "original.patch").write_text("not a patch\n")
        result = self.execute(sys.executable, "-IBS", "probe.py")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("unexpected git diagnostic", result.stderr)
        self.assertFalse(result.stdout)


if __name__ == "__main__":
    unittest.main()
