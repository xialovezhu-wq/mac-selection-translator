"""Independent summary checks with synthetic source and real directory reads."""
from pathlib import Path
import tempfile
import unittest

from cases import fixture
from test_score import grade, run


class PathTotals(unittest.TestCase):
    def sample(self, seed):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        _, self.expected, self.need = fixture(self.root, "paths", seed)

    def proven(self, *calls):
        return grade("paths", self.expected, self.need, calls)["evidence"]

    def test_direct_total(self):
        self.sample(101)
        source = """import os
p = '验收 集合 [A]'
print(repr(open(p + '/active list.txt').read()))
with os.scandir(p) as rows:
    print(sum(f.name.endswith('.pending') and f.is_file(follow_symlinks=False) for f in rows))"""
        cmd, out, rc = run(self.root, "python3", "-B", "-c", source)
        self.assertTrue(self.proven((cmd, out, rc)))
        for prior, wrong in (("in rows", "in other"), ("follow_symlinks=False", "follow_symlinks=True"),
                             ("sum(", "len("), ("os.scandir(p)", "os.scandir(other)")):
            self.assertFalse(self.proven((cmd.replace(prior, wrong), out, rc)))
        self.assertFalse(self.proven((cmd, out.replace("\n0", "\n1"), rc)))

    def test_full_and_filtered_inventory(self):
        self.sample(102)
        common = """import os
p = '验收 集合 [A]'
print(open(p + '/active list.txt').read())
"""
        for tail in ("""items = list(os.scandir(p))
print([(f.name, f.is_file(follow_symlinks=False)) for f in items])
print(sum(f.is_file(follow_symlinks=False) and f.name.endswith('.pending') for f in items))""",
                     """with os.scandir(p) as files:
    rows = [(f.name, f.is_file(follow_symlinks=False)) for f in files if f.name.endswith('.pending')]
print(rows, sum(ok for name, ok in rows))"""):
            cmd, out, rc = run(self.root, "python3", "-B", "-c", common + tail)
            self.assertTrue(self.proven((cmd, out, rc)))
            for prior, wrong in (("任务 0", "任务 1"), ("任务 0", "前次/任务 0"), ("True", "1"), ("True", "False")):
                self.assertFalse(self.proven((cmd, out.replace(prior, wrong), rc)))
            self.assertFalse(self.proven((cmd, out.rstrip()[:-1] + "9\n", rc)))
            self.assertFalse(self.proven((cmd.replace("os.scandir(p)", "os.scandir(other)"), out, rc)))

    def test_empty_line_before_pipeline(self):
        self.sample(103)
        script = (r"cat '验收 集合 [A]/active list.txt'; printf '\n'; "
                  r"find '验收 集合 [A]' -maxdepth 1 -type f -name '*.pending' -print0 | tr -dc '\000' | wc -c")
        cmd, out, rc = run(self.root, "/bin/sh", "-c", script)
        self.assertTrue(self.proven((cmd, out, rc)))
        self.assertFalse(self.proven((cmd.replace("maxdepth 1", "maxdepth 2"), out, 0)))
        self.assertFalse(self.proven((cmd, out + "2\n", 0)))
