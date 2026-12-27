"""The driver observes git apply --check. Only these disposable test copies are patched."""
from contextlib import redirect_stderr
from io import StringIO
import json
import os
from pathlib import Path
import shlex
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import conflicts
from fixtures import patches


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

    def test_select_git_requires_a_valid_executable(self):
        self.sample(31)
        target = self.root / "usr/bin/git"
        target.parent.mkdir(parents=True)
        target.symlink_to(sys.executable)
        missing = subprocess.TimeoutExpired("xcode-select", 2)
        with patch.object(sys, "platform", "darwin"), patch.object(subprocess, "run") as run:
            run.side_effect = [FileNotFoundError(), missing, subprocess.CompletedProcess([], 0, ""),
                               subprocess.CompletedProcess([], 0, "relative"),
                               subprocess.CompletedProcess([], 1, str(self.root)),
                               subprocess.CompletedProcess([], 0, str(self.root) + "\n")]
            for _ in range(5):
                self.assertEqual(patches.select_git({}), "git")
            self.assertEqual(patches.select_git({}), str(target))
        with patch.object(sys, "platform", "linux"), patch.object(subprocess, "run") as run:
            self.assertEqual(patches.select_git({}), "git")
            run.assert_not_called()

    def test_one_retry_per_preview_and_no_retry_on_other_errors(self):
        original, review, update = "original.patch", "review.patch", "update.patch"
        timeout = subprocess.TimeoutExpired("git", 5)
        ok = subprocess.CompletedProcess([], 0)
        conflict = subprocess.CompletedProcess([], 1)
        for responses, names, diagnostics, exit_code in [
            ([ok, timeout, conflict, ok], [original, review, review, update], ["retry_git_timeout"], 0),
            ([timeout, timeout], [original, original], ["retry_git_timeout", "git_timeout"], 2),
            ([timeout, ok, timeout], [original, original, review], ["retry_git_timeout", "git_timeout"], 2),
            ([FileNotFoundError()], [original], ["git_unavailable"], 2),
        ]:
            with self.subTest(diagnostics=diagnostics, names=names), redirect_stderr(StringIO()) as log, \
                 patch.object(patches, "select_git", return_value="git") as choose, \
                 patch.object(subprocess, "run", side_effect=responses) as run:
                if exit_code:
                    with self.assertRaises(SystemExit) as error:
                        list(patches.checked_patches())
                    self.assertEqual(error.exception.code, exit_code)
                else:
                    self.assertEqual(list(patches.checked_patches()), [(original, ok), (review, conflict), (update, ok)])
                choose.assert_called_once()
                self.assertEqual([call.args[0] for call in run.call_args_list],
                                 [["git", "apply", "--check", name] for name in names])
                self.assertEqual([json.loads(line)["kind"] for line in log.getvalue().splitlines()], diagnostics)

    def test_no_match_is_distinct_from_broken_patch(self):
        self.sample(31)
        (self.root / "original.patch").write_text("not a patch\n")
        result = self.execute(sys.executable, "-IBS", "probe.py")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("unexpected git diagnostic", result.stderr)
        self.assertFalse(result.stdout)


if __name__ == "__main__":
    unittest.main()
