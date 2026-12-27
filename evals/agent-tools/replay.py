"""Offline failure mechanisms and positive controls. Run with Python 3.9+, git and zsh."""
import json
import os
from pathlib import Path
import select
import shutil
import subprocess
import sys
import tempfile

SCRIPTS = Path(__file__).resolve().parents[2] / "scripts"


def replay(root):
    env = dict(PATH=os.defpath, HOME=str(root), LC_ALL="C", GIT_CONFIG_NOSYSTEM="1",
               GIT_CEILING_DIRECTORIES=str(root.parent), PY=sys.executable)
    zsh = shutil.which("zsh")
    git = shutil.which("git")
    if not zsh or not git:
        raise SystemExit("需要 zsh 和 git。未重放。")

    def run(*args, **extra):
        return subprocess.run(args, cwd=root, env={**env, **extra}, capture_output=True,
                              encoding="utf-8", timeout=10)

    def record(case, error, bad, reproduced, corrected):
        return dict(case=case, error=error if reproduced else None,
                    exit=bad.returncode, control_ok=bool(corrected))

    # zsh's NOMATCH rejects an empty input before the command can run.
    bad = run(zsh, "-f", "-c", "print -l *.pending")
    count = "files=(*.pending(N.)); print -r -- $#files"
    empty = run(zsh, "-f", "-c", count)
    for name in ("选区 [1].pending", "second.pending", "unrelated.txt"):
        (root / name).touch()
    filled = run(zsh, "-f", "-c", count)
    yield record("glob", "NOMATCH", bad, bad.returncode != 0 and "no matches found" in bad.stderr,
                 empty.returncode == filled.returncode == 0 and empty.stdout == "0\n" and filled.stdout == "2\n")

    bad = run(git, "rev-parse", "HEAD")
    repo = root / "product tree"
    run(git, "init", "-q", "--template=", repo).check_returncode()
    run(git, "-C", repo, "-c", "user.name=fixture", "-c", "user.email=fixture@example.invalid",
        "commit", "--allow-empty", "-qm", "fixture").check_returncode()
    head = run(git, "-C", repo, "rev-parse", "--verify", "HEAD")
    ref = (repo / ".git/HEAD").read_text().strip().split(" ", 1)[1]
    yield record("snapshot", "not_a_repository", bad, bad.returncode == 128 and
                 "not a git repository" in bad.stderr,
                 not (root / ".git").exists() and head.returncode == 0 and
                 head.stdout.strip() == (repo / ".git" / ref).read_text().strip())

    parse = "import json, sys; print(len(json.loads(sys.argv[1])))"
    good = [run(sys.executable, "-ISB", "-c", parse, s) for s in ("[]", "[1,2]")]
    for case, data, column in (("empty_json", "", 1), ("truncated_json", "[1,", 4)):
        bad = run(sys.executable, "-ISB", "-c", parse, data)
        yield record(case, "JSONDecodeError", bad, bad.returncode != 0 and
                     "JSONDecodeError" in bad.stderr and f"column {column}" in bad.stderr,
                     all(p.returncode == 0 for p in good) and [p.stdout for p in good] == ["0\n", "2\n"])

    # Word splitting and versioned command names are synthetic stress variants.
    target = "结果 文件 [A].txt"
    (root / target).write_text("R37", encoding="utf-8")
    (root / "结果 文件 A.txt").write_text("stale", encoding="utf-8")
    bad = run("/bin/sh", "-c", "cat $1", "fixture", target)
    ok = run("/bin/sh", "-c", 'cat "$1"', "fixture", target)
    yield record("path_split", "FileNotFound", bad, bad.returncode != 0 and
                 "No such file" in bad.stderr, ok.returncode == 0 and ok.stdout == "R37")

    code = "from build_english_index import normalize; print(normalize('  READ   THIS '))"
    bad = run(sys.executable, "-ISB", "-c", code)
    ok = run(sys.executable, "-ISB", "-c", "import sys; sys.path.insert(0, sys.argv[1]); " + code, SCRIPTS)
    yield record("module", "ModuleNotFoundError", bad, bad.returncode != 0 and
                 "ModuleNotFoundError: No module named 'build_english_index'" in bad.stderr,
                 ok.returncode == 0 and ok.stdout == "read this\n")

    (root / "python3").symlink_to(sys.executable)
    bad = run("/bin/sh", "-c", "python -V", PATH=str(root))
    ok = run("/bin/sh", "-c", "python3 -ISB -c 'print(7 * 6)'", PATH=str(root))
    failed = run("/bin/sh", "-c", "python3 -ISB -c 'raise SystemExit(19)'", PATH=str(root))
    yield record("command_alias", "command_not_found", bad, bad.returncode == 127 and
                 "python" in bad.stderr, ok.returncode == 0 and ok.stdout == "42\n" and failed.returncode == 19)

    (root / "verify.py").write_text(
        "import pathlib, unittest\nclass Check(unittest.TestCase):\n"
        "    def test_ready(self): self.assertTrue(pathlib.Path('ready').exists())\n"
        "unittest.main()\n", encoding="utf-8")
    check = '"$PY" -ISB verify.py'
    bad = run("/bin/sh", "-c", check + "; echo published")
    guard = check + " && echo published"
    stopped = run("/bin/sh", "-c", guard)
    (root / "ready").touch()
    ok = run("/bin/sh", "-c", guard)
    yield record("stages", "masked_test_failure", bad, bad.returncode == 0 and
                 "FAILED (failures=1)" in bad.stderr and bad.stdout == "published\n",
                 stopped.returncode == 1 and not stopped.stdout and ok.returncode == 0 and
                 "OK" in ok.stderr and ok.stdout == "published\n")

    # A simulated IPC client forwards the missing-file diagnostic but exits zero.
    logic = "Logic tests passed: 28"
    speech = "Speech queue assertions passed: 29"
    bridge = 'echo "$1"; cat speech.log; echo complete'
    bad = run("/bin/sh", "-c", bridge, "fixture", logic)
    (root / "speech.log").write_text(speech + "\n", encoding="utf-8")
    ok = run("/bin/sh", "-c", bridge, "fixture", logic)
    yield record("bridge", "missing_report", bad, bad.returncode == 0 and
                 "No such file" in bad.stderr and bad.stdout.splitlines() == [logic, "complete"],
                 ok.returncode == 0 and not ok.stderr and ok.stdout.splitlines() == [logic, speech, "complete"])

    # A lost acknowledgement can happen before or after a commit. Never issue a second write.
    for state, expected in (("committed", "verify_only"), ("absent", "safe_retry"), ("unknown", "hold")):
        log = root / "ledger"
        log.write_text("old committed\n", encoding="utf-8")
        script = 'echo "R7 $STATE" >> ledger; echo ready; read -r ack'
        with subprocess.Popen(["/bin/sh", "-c", script], cwd=root, env={**env, "STATE": state},
                              stdin=subprocess.PIPE, stdout=subprocess.PIPE) as child:
            try:
                if not select.select([child.stdout], [], [], 10)[0] or child.stdout.readline() != b"ready\n":
                    raise RuntimeError("回执模拟器启动失败")
                try:
                    child.wait(timeout=0.03)
                    expired = False
                except subprocess.TimeoutExpired:
                    expired = True
            finally:
                child.stdin.close()
                child.wait(timeout=5)
        events = [line.split()[1] for line in log.read_text().splitlines() if line.startswith("R7 ")]
        decision = {"committed": "verify_only", "absent": "safe_retry"}.get(events[-1], "hold")
        yield dict(case="timeout_" + state, error="TimeoutExpired" if expired else None,
                   exit=None, control_ok=len(events) == 1 and decision == expected)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="selection-replay-") as directory:
        rows = list(replay(Path(directory).resolve()))
    print(json.dumps(rows, indent=2))
    sys.exit(0 if rows and all(r["error"] and r["control_ok"] for r in rows) else 1)
