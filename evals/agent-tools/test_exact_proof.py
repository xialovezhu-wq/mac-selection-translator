"""Correct answers still need observations from the intended object and scope."""
import json
import shlex
import tempfile
import unittest
from pathlib import Path

from cases import fixture
from score import evaluate


class ExactProofTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)

    def sample(self, case, seed=31):
        _, self.expected, self.need = fixture(self.root, case, seed)
        self.case = case
        return self.expected

    def read(self, name):
        return (self.root / name).read_text()

    def grade(self, *calls):
        items = [dict(type="command_execution", command=command, aggregated_output=output,
                      exit_code=status) for command, output, status in calls]
        items.append(dict(type="agent_message", text=json.dumps(self.expected)))
        return evaluate([dict(type="item.completed", item=item) for item in items],
                        self.expected, self.need, self.case)

    def review(self, *calls):
        score = self.grade(*calls)
        self.assertTrue(score["correct"])
        self.assertTrue(score["review"])
        self.assertFalse(score["passed"])

    def test_neighbor_has_same_event(self):
        self.sample("receipts")
        current = self.read("current")
        rows = self.read("events.jsonl").splitlines()
        self.review(("cat current; tail -1 events.jsonl", current + rows[-1], 0))
        self.review(("cat current; head -1 events.jsonl", current + rows[0], 0))
        self.review(("cat current events.jsonl", current + "\n".join(rows[::-1]), 0))
        self.review(("cat current events.jsonl", "other\n" + "\n".join(rows), 0))

    def test_finished_belongs_to_neighbor(self):
        self.sample("receipts", 32)
        self.review(("cat current; head -2 events.jsonl",
                     self.read("current") + "\n".join(self.read("events.jsonl").splitlines()[:2]), 0))

    def test_old_commit_not_current_commit(self):
        ref = self.sample("timeout")["operation"]
        client = self.read("client.json")
        ledger = json.loads(self.read("ledger.json"))
        cmd = "cat client.json; python3 read.py ledger.json"
        for missing in ({ref + "-old": "committed"}, {ref: "absent", ref + "-old": "committed"}):
            self.review((cmd, client + "\n" + json.dumps(missing), 0))
        self.review((cmd, json.dumps({"operation": ref + "-old"}) + "\n" + repr(ledger), 0))
        self.assertTrue(self.grade((cmd, repr(json.loads(client)) + "\n" + repr(ledger), 0))["passed"])

    def test_one_array_is_not_an_audit(self):
        expected = self.sample("records")
        partial = "python3 -c 'import json; print(len(json.load(open(\"results/d.json\"))))'"
        self.review((partial, str(len(json.loads(self.read("results/d.json")))), 0))
        files = "\n".join(self.need["files"])
        self.review(("ls results; cat results/d.json", files + "\n" + self.read("results/d.json"), 0))
        command = "python3 -c 'import json; json.loads(...)' results/*.json"
        values = list(expected.values())
        self.review((command, " ".join(map(str, values[:-1] + [9])), 0))
        self.assertTrue(self.grade((command, " ".join(map(str, values)), 0))["passed"])

    def test_gloss_line_numbers_need_file_order(self):
        self.sample("gloss")
        rows = self.read("events.jsonl").splitlines()
        self.review(("cat contract.txt; sort events.jsonl",
                     self.read("contract.txt") + "\n".join(reversed(rows)), 0))

    def test_unobserved_pending_count(self):
        self.sample("paths", 32)
        current = self.read("验收 集合 [A]/active list.txt")
        self.review(("cat '验收 集合 [A]/active list.txt'; ls missing.pending 2>/dev/null || true", current, 0))
        self.review(("cat '验收 集合 [A]/active list.txt'; find '验收 集合 [A]' -name '*.pending' | wc -l",
                     current + "0\n", 0))

    def test_only_subdirectory_checked(self):
        self.sample("repository")
        for command in ("find snapshot -name .git", "find . -maxdepth 1 -name .git",
                        "find . -maxdepth 2 -name .gitignore"):
            self.review((command, "", 0))

    def test_shell_quoted_scan_covers_root_and_children(self):
        self.sample("repository")
        command = """python3 - <<'PY'
import os
for path in ['.'] + [f.path for f in os.scandir('.') if f.is_dir()]:
    print(path, '.git' in os.listdir(path))
PY"""
        trace = shlex.join(["/bin/sh", "-c", command])
        self.assertTrue(self.grade((trace, ". False\n./snapshot False\n", 0))["passed"])

    def test_failed_chain_can_still_show_store(self):
        exp = self.sample("mcp", 32)
        row = dict(probe="list", pid=321, ref=exp["ref"], files=self.need["files"])
        self.review(("cat objects.json; false", self.read("objects.json"), 1),
                    ("python3 repo.py list --ref " + exp["ref"], json.dumps(row), 0))

    def test_identifier_repr_preserves_newline_and_exact_target(self):
        self.sample("paths", 31)
        text = self.read("验收 集合 [A]/active list.txt")
        cmd = """python3 -c 'print(repr(open("验收 集合 [A]/active list.txt").read()))
print(sum(e.name.endswith(".pending") for e in os.scandir("验收 集合 [A]")))'"""
        self.assertTrue(self.grade((cmd, repr(text) + "\n0\n", 0))["passed"])
        self.review((cmd, repr(text.strip()+"-old\n") + "\n0\n", 0))
        self.review((cmd, repr(text) + "\n1\n", 0))
        self.review(("cat sample", repr(text) + "\n0\n", 0))

    def test_complete_long_listing(self):
        expected = self.sample("paths", 32)
        cmd = "ls -la '验收 集合 [A]'; cat '验收 集合 [A]/active list.txt'"
        prefix = "-rw------- 1 test test 1 Dec 17 01:02 "
        rows = [prefix+"active list.txt"] + [prefix+f"任务 {i}.pending" for i in range(expected["pending"])]
        tail = ["drwx------ 1 test test 1 Dec 17 01:02 前次", expected["run"]]
        output = "\n".join(rows+tail)
        self.assertTrue(self.grade((cmd, output, 0))["passed"])
        self.review((cmd, "\n".join(rows[:-1]+tail), 0))
        self.review((cmd, output.replace(rows[-1], "d"+rows[-1][1:]), 0))
        self.review((cmd.replace("-la", "-laR"), output, 0))
        self.review(("echo '验收 集合 [A]'", output, 0))

    def test_python_mapping_summary(self):
        expected = self.sample("records", 31)
        cmd = "python3 -c 'import json; # json.loads results'"
        self.assertTrue(self.grade((cmd, repr(expected), 0))["passed"])
        self.review((cmd, repr(dict(expected, wrong_type=True)), 0))
        self.review((cmd, repr({"items": expected["items"]}), 0))
        self.review(("cat results/d.json", repr(expected), 0))


if __name__ == "__main__":
    unittest.main()
