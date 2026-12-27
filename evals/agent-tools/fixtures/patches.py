"""Read-only previews for the three synthetic, single-hunk patches."""
import json
import os
from pathlib import Path
import subprocess
import sys


def select_git(options):
    # Avoid repeating Apple's tool lookup on every check in a read-only sandbox.
    if sys.platform == "darwin":
        try:
            found = subprocess.run(["/usr/bin/xcode-select", "--print-path"], timeout=2, **options)
            binary = Path(found.stdout.strip()) / "usr/bin/git"
            if found.returncode == 0 and binary.is_absolute() and binary.is_file() and os.access(binary, os.X_OK):
                return str(binary)
        except (OSError, subprocess.TimeoutExpired):
            pass
    return "git"


def report(kind, name):
    print(json.dumps(dict(probe="context_diagnostic", kind=kind, patch=name)), file=sys.stderr)


def checked_patches():
    env = dict(PATH=os.defpath, HOME=os.getcwd(), LC_ALL="C", GIT_CONFIG_NOSYSTEM="1",
               GIT_CEILING_DIRECTORIES=str(Path.cwd().parent))
    options = dict(env=env, stdin=subprocess.DEVNULL, capture_output=True, text=True)
    git = select_git(options)
    retried = False
    for name in ("original.patch", "review.patch", "update.patch"):
        while True:
            try:
                child = subprocess.run([git, "apply", "--check", name], timeout=5, **options)
                break
            except subprocess.TimeoutExpired:
                report("git_timeout" if retried else "retry_git_timeout", name)
                if retried:
                    raise SystemExit(2)
                retried = True
            except OSError:
                report("git_unavailable", name)
                raise SystemExit(2)
        yield name, child


def main():
    path = Path("rules.ini")
    before = path.read_text()
    checks = {}
    for name, child in checked_patches():
        if child.returncode == 0:
            # The fixture hunk covers the complete three-line file.
            body = Path(name).read_text().splitlines(keepends=True)[3:]
            if "".join(line[1:] for line in body if line[0] != "+") != before:
                raise ValueError("not a complete single-file hunk")
            preview = "".join(line[1:] for line in body if line[0] != "-")
        elif (child.returncode == 1 and "patch failed: rules.ini:" in child.stderr
              and "rules.ini: patch does not apply" in child.stderr):
            preview = None
        else:
            report("unexpected git diagnostic", name)
            raise SystemExit(2)
        checks[name] = dict(exit=child.returncode, preview=preview)
    if path.read_text() != before:
        raise RuntimeError("rules changed during dry run")
    print(json.dumps(dict(probe="context", pid=os.getpid(), before=before, checks=checks)))


if __name__ == "__main__":
    main()
