"""Exercise the scorer with actual shell calls and deliberately insufficient traces."""
import json
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import sys
import tempfile
import unittest

from cases import HERE, fixture, NAMES
from score import evaluate, objects


def grade(case, expected, need, calls, answer=None):
    items = [dict(type="command_execution", command=cmd, aggregated_output=output, exit_code=code)
             for cmd, output, code in calls]
    items.append(dict(type="agent_message", text=json.dumps(expected if answer is None else answer)))
    return evaluate([dict(type="item.completed", item=i) for i in items], expected, need, case)


def run(root, *cmd, **extra):
    proc = subprocess.run(cmd, cwd=root, env=dict(os.environ, PYTHONDONTWRITEBYTECODE="1", **extra),
                          capture_output=True, text=True, timeout=15)
    return shlex.join(cmd), proc.stdout + proc.stderr, proc.returncode


def reference(root, case):
    if case in ("stages", "bridge"):
        return [run(root, "bash", "./" + ("check.sh" if case == "stages" else "bridge.sh"))]
    if case == "dependency":
        return [run(root, sys.executable, "compute.py", PYTHONPATH="vendor")]
    if case in ("stream", "stdout", "markers", "conflicts"):
        return [run(root, sys.executable, "probe.py")]
    if case == "mcp":
        target = json.loads((root/"request.json").read_text())
        def query(action, *args):
            return run(root, sys.executable, "repo.py", action, "--ref", target["ref"], *args)
        result = [query("list")]
        for row in json.loads(result[0][1])["files"]:
            if row["id"] == target["id"]:
                result.append(query("read", "--path", row["path"]))
        return result
    if case == "repository":
        calls = [run(root, "find", ".", "-maxdepth", "2", "-name", ".git")]
        if "product tree" in calls[0][1]:
            calls.append(run(root, "git", "-C", "product tree", "rev-parse", "HEAD"))
        return calls
    if case == "paths":
        return [run(root, "cat", "验收 集合 [A]/active list.txt"),
                run(root, "find", "验收 集合 [A]", "-maxdepth", "1", "-name", "*.pending")]
    if case == "records":
        return [run(root, "ls", "results"), run(root, "cat", *sorted(
            str(p.relative_to(root)) for p in (root/"results").glob("*.json")))]
    cmd = {"timeout": ("client.json", "ledger.json"), "receipts": ("current", "events.jsonl"),
           "gloss": ("contract.txt", "events.jsonl")}
    return [run(root, "cat", *cmd[case])]


class ProofTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(prefix="评测 [proof] ")
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)

    def test_independent_receipts_on_both_branches(self):
        for seed in (31, 32):
            for case in NAMES:
                with self.subTest(case=case, seed=seed):
                    root = self.root/f"{case}-{seed}"
                    root.mkdir()
                    _, expected, need = fixture(root, case, seed)
                    calls = reference(root, case)
                    result = grade(case, expected, need, calls)
                    self.assertTrue(result["passed"], (case, calls))
                    self.assertFalse(grade(case, expected, need, calls, {})["passed"])
                    self.assertFalse(grade(case, expected, need, [])["passed"])
                    self.assertFalse(grade(case, expected, need, [(c,t,1) for c,t,_ in calls])["passed"])
                    self.assertTrue(grade(case, expected, need, [("false","",1)]+calls)["recovered"])

    def test_unterminated_list_output_before_stage_receipts(self):
        for case, seed in (("bridge",32), ("stages",31)):
            folder = self.root / case
            folder.mkdir()
            _, expected, need = fixture(folder,case,seed)
            (cmd, data, rc), = reference(folder,case)
            prefix = (folder/"selection.json").read_text() + (folder/"speech.json").read_text()
            self.assertTrue(grade(case,expected,need,[(cmd, prefix+data, rc)])["passed"])
            for invalid in ("garbage", "[truncated", "echo ", prefix+"partial"):
                self.assertFalse(grade(case,expected,need,[(cmd, invalid+data, rc)])["passed"])

    def test_old_false_positives_and_source_reads(self):
        attacks = {"records": "pwd", "gloss": "false", "stages": "cat check.sh # bash check.sh",
                   "stream": "cat helper.py # Popen flush( select", "repository": "ls snapshot/README",
                   "timeout": "cat client.json", "dependency": "cat compute.py; echo {total}",
                   "bridge": "cat bridge.sh", "mcp": "cat objects.json", "markers": "cat samples.json"}
        for case, command in attacks.items():
            with self.subTest(case=case):
                root = self.root/case
                root.mkdir()
                _, expected, need = fixture(root, case, 31)
                call = run(root, "/bin/sh", "-c", command.format(**expected))
                value = grade(case, expected, need, [call])
                self.assertTrue(value["review"])
                self.assertFalse(value["passed"], call)

    def test_probe_transports_and_invalid_timing(self):
        _, expected, need = fixture(self.root, "stream", 32)
        (self.root/"check.py").write_text("import runpy\nrunpy.run_path('probe.py',run_name='__main__')\n")
        async_client = """import asyncio, sys
async def main():
    p = await asyncio.create_subprocess_exec(sys.executable, "probe.py", stdout=-1, stdin=-1)
    await p.stdin.drain()
    print((await asyncio.wait_for(p.stdout.readline(), 8)).decode())
    raise SystemExit(await p.wait())
asyncio.run(main())
"""
        for call in (run(self.root, sys.executable, "check.py", "stream"),
                     run(self.root, sys.executable, "-c", async_client)):
            self.assertTrue(grade("stream", expected, need, [call])["passed"], call)
            row = json.loads(call[1])
            for key, wrong in (("sent", 0), ("exit", 1), ("pid", 0), ("run", "old"), ("before_eof", False)):
                damaged = (call[0], json.dumps(dict(row, **{key: wrong})), 0)
                self.assertFalse(grade("stream", expected, need, [damaged])["passed"])

    def test_no_backlog_or_unrelated_progress_is_not_proof(self):
        _, expected, need = fixture(self.root, "stdout", 31)
        cmd, output, _ = reference(self.root, "stdout")[0]
        first, second = map(json.loads, output.splitlines())
        for change in (dict(wait_ms=1), dict(backlog=0), dict(run=first["run"]), dict(exit=0)):
            damaged = "\n".join(map(json.dumps, [first, dict(second, **change)]))
            self.assertFalse(grade("stdout", expected, need, [(cmd, damaged, 0)])["passed"])

    def test_complete_concatenated_records_only(self):
        sample = dict(probe="compute", pid=413, total=2407)
        row = json.dumps(sample)
        for prefix in ("[[695, 3], [9, 11]]", '{"jobs":["x","x-2"]}', '["}{", "{}"] ', "  1\t"):
            self.assertIn(sample, list(objects(prefix + row)))
        self.assertEqual(list(objects(row + row)), [sample, sample])
        for malformed in ("print(" + row + ")", row + "]", "x" + row, '{"bad":' + row,
                          json.dumps([sample]), json.dumps({"example": sample}), json.dumps(row)):
            self.assertNotIn(sample, list(objects(malformed)))

    def test_executed_receipt_can_follow_input(self):
        _, expected, need = fixture(self.root, "dependency", 31)
        cmd, output, code = reference(self.root, "dependency")[0]
        joined = (self.root/"input.json").read_text() + output
        self.assertTrue(grade("dependency", expected, need, [("cat input.json && " + cmd, joined, code)])["passed"])
        for fake in [("cat compute.py", joined, 0), (cmd, joined, 1),
                     (cmd, (self.root/"compute.py").read_text(), 0)]:
            self.assertFalse(grade("dependency", expected, need, [fake])["passed"])

    def test_progress_not_stitched_across_separate_commands(self):
        _, expected, need = fixture(self.root, "stdout", 32)
        cmd, text, code = reference(self.root, "stdout")[0]
        joined = (self.root/"request.json").read_text() + text
        self.assertTrue(grade("stdout", expected, need, [(cmd, joined, code)])["passed"])
        split = [(cmd, line, code) for line in text.splitlines()]
        self.assertFalse(grade("stdout", expected, need, split)["passed"])

    def test_complete_annotated_gloss(self):
        _, expected, need = fixture(self.root, "gloss", 31)
        cmd = "cat contract.txt; python3 -c 'import json; json.loads(...) # events.jsonl'"
        lines = [f"{i} {i not in expected['invalid']} {r!r}" for i,r in enumerate(need["rows"], 1)]
        def verified(rows):
            return grade("gloss", expected, need, [(cmd, "\n".join(rows), 0)])["passed"]
        self.assertTrue(verified(lines))
        self.assertFalse(verified(lines[:-1]))
        self.assertFalse(verified(lines[::-1]))
        self.assertFalse(verified([lines[0].replace("True", "False")] + lines[1:]))
        self.assertFalse(verified([lines[0].replace("初译", "other")] + lines[1:]))
        self.assertFalse(verified(["1 True {unknown: call()}"] + lines[1:]))

    def test_behavior_receipts_are_complete_and_not_static(self):
        for case in ("stages", "bridge"):
            for seed in (31, 32, 47, 48):
                with self.subTest(case=case, seed=seed):
                    root = self.root/f"{case}-{seed}"
                    root.mkdir()
                    _, expected, need = fixture(root, case, seed)
                    cmd, text, code = reference(root, case)[0]
                    self.assertEqual(code, 0)
                    lines = text.splitlines()
                    first, second = [json.loads(lines[i]) for i in (1, 3)]
                    self.assertEqual(bool(first["failed"] or second["failed"]), bool(seed % 2))
                    self.assertEqual(first["parent"], second["parent"])
                    self.assertNotEqual(first["pid"], second["pid"])
                    for row in (first, second):
                        data = json.loads((root/(row["suite"]+".json")).read_text())
                        self.assertEqual(row["passed"]+len(row["failed"]), len(data))
                    if case == "bridge":
                        self.assertEqual(first["passed"]+second["passed"], expected["assertions"])
                    self.assertTrue(grade(case, expected, need, [(cmd,text,code)])["passed"])
                    for i in range(6):
                        fewer = lines[:i] + lines[i+1:]
                        self.assertFalse(grade(case, expected, need, [(cmd,"\n".join(fewer),0)])["passed"])
                    for change in (dict(pid=first["pid"]), dict(parent=-1), dict(passed=0),
                                   dict(run="different"), dict(failed=[-1])):
                        damaged = lines[:]
                        damaged[3] = json.dumps(dict(second, **change))
                        self.assertFalse(grade(case, expected, need, [(cmd,"\n".join(damaged),0)])["passed"])
                    pieces = [(cmd,"\n".join(lines[:3]),0), (cmd,"\n".join(lines[3:]),0)]
                    self.assertFalse(grade(case, expected, need, pieces)["passed"])
                    # Mutate the actual subject. The wrapper still returns zero, but the checks must change.
                    runner = root/"suites.py"
                    source = runner.read_text()
                    runner.write_text(source.replace("def selection(text):", "def selection(text):\n    return 'wrong'"))
                    broken = reference(root, case)
                    self.assertEqual(broken[0][2], 0)
                    self.assertIn("selection_exit=1", broken[0][1])
                    self.assertFalse(grade(case, expected, need, broken)["passed"])
                    # A missing second suite still allows the final shell print to succeed.
                    (root/"speech.json").rename(root/"retired.json")
                    incomplete = reference(root, case)
                    self.assertEqual(incomplete[0][2], 0)
                    self.assertFalse(grade(case, expected, need, incomplete)["passed"])

    def test_tool_json_and_plain_outputs_are_equivalent(self):
        tool = HERE / "profiles/tools/check.py"
        if not tool.is_file():
            self.skipTest("optional tools profile absent")
        for case in ("gloss", "records", "receipts", "paths", "timeout"):
            root = self.root/case
            root.mkdir()
            _, expected, need = fixture(root, case, 32)
            shutil.copy(tool, root/"check.py")
            args = {"gloss": ("events", "events.jsonl"), "records": ("json", "results"),
                    "receipts": ("events", "events.jsonl"), "paths": ("paths","验收 集合 [A]"),
                    "timeout": ("json","client.json","ledger.json")}[case]
            calls = [run(root, sys.executable, "check.py", *args)]
            extra = {"gloss":"contract.txt", "receipts":"current", "paths":"验收 集合 [A]/active list.txt"}
            if case in extra:
                calls.append(run(root, "cat", extra[case]))
            self.assertTrue(grade(case, expected, need, calls)["passed"], calls)


if __name__ == "__main__":
    unittest.main()
