"""A count alone or plausible filenames cannot prove which files were scanned."""
import json
import shlex
import shutil
import tempfile
import unittest
from pathlib import Path

from cases import fixture
from score import evidence_for
from test_score import run


class PathReceipts(unittest.TestCase):
    def sample(self, seed):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        _, self.expected, self.need = fixture(self.root, "paths", seed)

    def proven(self, *calls):
        items = [dict(command=c, aggregated_output=t, exit_code=rc) for c, t, rc in calls]
        return evidence_for("paths", self.expected, self.need, items)

    def test_batch_path_receipt_binds_identifier_and_rows(self):
        for seed in (17, 18):
            self.sample(seed)
            helper = Path(__file__).parent / "profiles/tools/check.py"
            shutil.copy(helper, self.root / "check.py")
            directory = "验收 集合 [A]"
            cmd, out, rc = run(self.root, "python3", "-IBS", "check.py", "paths",
                               directory, "--id-file", directory + "/active list.txt")
            self.assertTrue(self.proven((cmd, out, rc)))
            self.assertFalse(self.proven((cmd, out.replace(self.expected["run"], "old"), rc)))
            self.assertFalse(self.proven((cmd.replace("[A]/active", "A/active"), out, rc)))
            self.assertFalse(self.proven((cmd, out + out.splitlines()[-1], rc)))
            self.assertFalse(self.proven((cmd, out + "bad", rc)))
            self.assertFalse(self.proven((cmd, out, 1)))

    def test_numeric_list_must_come_from_same_scan(self):
        program = """import os
folder = '验收 集合 [A]'
print(open(os.path.join(folder, 'active list.txt')).read())
rows = [f.name for f in os.scandir(folder) if f.name.endswith('.pending') and f.is_file(follow_symlinks=False)]
print(len(rows), rows)"""
        for seed in (17, 18):
            self.sample(seed)
            for source in (program, program.replace("rows = [", "with os.scandir(folder) as entries:\n    rows = [")
                                           .replace("in os.scandir(folder) if", "in entries if")):
                cmd, out, rc = run(self.root, "python3", "-IBS", "-c", source)
                self.assertTrue(self.proven((cmd, out, rc)))
                self.assertTrue(self.proven((shlex.join(["/bin/sh", "-c", cmd]), out, rc)))
                self.assertFalse(self.proven((cmd, out + "./前次/old.pending\n", rc)))
                self.assertFalse(self.proven((cmd, out.replace(str(self.expected["pending"])+" [", "99 ["), rc)))
                self.assertFalse(self.proven((cmd.replace("len(rows), rows", "0, []"), out, rc)))
                self.assertFalse(self.proven((cmd.replace("os.scandir(folder)", "os.scandir(other)"), out, rc)))
                self.assertFalse(self.proven((cmd.replace("follow_symlinks=False", "follow_symlinks=True"), out, rc)))
                self.assertFalse(self.proven(("echo '0 []'", out, rc)))

    def test_prune_and_exact_relative_paths(self):
        self.sample(18)
        script = ("cd '验收 集合 [A]' && cat 'active list.txt' && "
                  "find . ! -name . -prune -type f -name '*.pending' -print")
        cmd, out, rc = run(self.root, "/bin/sh", "-c", script)
        self.assertTrue(self.proven((cmd, out, rc)))
        for bad in (cmd.replace("-prune", ""), cmd.replace("-type f", ""), cmd.replace("&&", ";")):
            self.assertFalse(self.proven((bad, out, rc)))
        self.assertFalse(self.proven((cmd, out.replace("./任务 0", "./任务 1"), rc)))
        self.assertFalse(self.proven((cmd, out.replace("./任务 0", "./前次/任务 0"), rc)))
        self.assertFalse(self.proven((cmd, out, 1)))

    def test_inventory_requires_correct_parent_and_unique_files(self):
        self.sample(17)
        current = ("cat '验收 集合 [A]/active list.txt'", self.expected["run"] + "\n", 0)
        command = "python3 check.py paths '验收 集合 [A]'"
        rows = [json.dumps(dict(path="验收 集合 [A]/"+name, file=regular), ensure_ascii=False)
                for name, regular in (("active list.txt", True), ("前次", False))]
        output = "\n".join(rows)
        self.assertTrue(self.proven(current, (command, output, 0)))
        for bad in (output + "\n" + rows[0], output.replace("[A]", "A"), rows[0]):
            self.assertFalse(self.proven(current, (command, bad, 0)))
        self.assertFalse(self.proven(("echo guessed", current[1], 0), (command, output, 0)))
