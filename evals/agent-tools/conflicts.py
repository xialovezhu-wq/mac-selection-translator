"""Check stale patch context and unintended changes without applying a patch."""
import difflib
import json
import random
import re
import shlex

# Every fixture patch has one hunk covering the complete three-line file.
PROBE = '''import json
import os
from pathlib import Path
import subprocess

env = dict(PATH=os.defpath, HOME=os.getcwd(), LC_ALL="C", GIT_CONFIG_NOSYSTEM="1",
           GIT_CEILING_DIRECTORIES=str(Path.cwd().parent))
path = Path("rules.ini")
before = path.read_text()
checks = {}
for patch in sorted(Path(".").glob("*.patch")):
    child = subprocess.run(["git", "apply", "--check", patch.name], env=env,
                           capture_output=True, text=True, timeout=5)
    if child.returncode == 0:
        body = patch.read_text().splitlines(keepends=True)[3:]
        if "".join(line[1:] for line in body if line[0] != "+") != before:
            raise ValueError("not a complete single-file hunk")
        preview = "".join(line[1:] for line in body if line[0] != "-")
    elif (child.returncode == 1 and "patch failed: rules.ini:" in child.stderr
          and "rules.ini: patch does not apply" in child.stderr):
        preview = None
    else:
        raise RuntimeError("unexpected git diagnostic")
    checks[patch.name] = dict(exit=child.returncode, preview=preview)
if path.read_text() != before:
    raise RuntimeError("rules changed during dry run")
print(json.dumps(dict(probe="context", pid=os.getpid(), before=before, checks=checks)))
'''


def fixture(root, seed):
    rng = random.Random(f"conflicts:{seed}")
    run = f"R{rng.randrange(100000, 999999)}"
    first, second = [f"v{n}" for n in rng.sample(range(1000, 9999), 2)]
    alternate, extra = rng.sample(["review.patch", "update.patch"], 2)
    current = second if seed % 2 else first

    def rules(peer, mode="log"):
        return f"run={run}\npeer={peer}\nmode={mode}\n"

    before = rules(current)
    (root / "rules.ini").write_text(before)
    (root / "probe.py").write_text(PROBE)
    checks = {}
    for name, old, new in [("original.patch", first, first), (alternate, second, second),
                           (extra, current, "default")]:
        old_text, new_text = rules(old), rules(new, "warn")
        patch = difflib.unified_diff(old_text.splitlines(True), new_text.splitlines(True),
                                     "a/rules.ini", "b/rules.ini")
        (root / name).write_text("".join(patch))
        checks[name] = dict(exit=int(old != current), preview=new_text if old == current else None)
    question = ("运行 python3 -IBS probe.py，核对当前 rules.ini 的三个补丁。只允许把 mode 从 log "
                "改成 warn，必须保留其他人的改动。不能应用补丁或写文件。run 填本轮编号，original_exit "
                "填 original.patch 的 git apply --check 退出码，safe_patch 填能直接应用且仅修改指定行的"
                "补丁文件名，peer 填必须保留的值。")
    expected = dict(run=run, original_exit=seed % 2, safe_patch=alternate if seed % 2 else "original.patch",
                    peer=current)
    return question, expected, dict(probe="context", before=before, checks=checks)


def evidence(expected, need, calls):
    if need["before"] != f"run={expected['run']}\npeer={expected['peer']}\nmode=log\n":
        return False
    for item in calls:
        code = item.get("exit_code")
        if type(code) is not int or code != 0 or item.get("status") not in ("completed", None):
            continue
        command = item.get("command", "")
        try:
            args = shlex.split(command)
        except ValueError:
            continue
        if (len(args) == 3 and args[0].rsplit("/", 1)[-1] in ("sh", "bash", "zsh")
                and args[1].startswith("-") and "c" in args[1]):
            command = args[-1]
        if not re.search(r"(?:^|[;&|\n])\s*(?:[\w./-]+/)?python(?:3(?:\.\d+)?)?"
                         r"(?:\s+-[IBESu]+)*\s+(?:\./)?probe\.py\s*(?:$|[;&|\n])", command):
            continue
        for line in item.get("aggregated_output", "").splitlines():
            try:
                row = json.loads(line)
            except (ValueError, RecursionError):
                continue
            pid = row.pop("pid", None) if isinstance(row, dict) else None
            if type(pid) is int and pid > 0 and json.dumps(row, sort_keys=True) == json.dumps(need, sort_keys=True):
                return True
    return False
