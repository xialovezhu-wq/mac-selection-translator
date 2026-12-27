"""Two synthetic behavior checks. Run one suite per process without any native app."""
import json
import os
from pathlib import Path
import sys
import unicodedata


def selection(text):
    return " ".join(unicodedata.normalize("NFKC", text).casefold().split())


def speech(current, sender, phase, cancelled):
    return sender == current and phase == "finished" and not cancelled


if __name__ == "__main__":
    name, run = sys.argv[1:]
    check = {"selection": selection, "speech": speech}[name]
    samples = json.loads(Path(name + ".json").read_text())
    passed, failures = 0, []
    for identifier, arguments, expected in samples:
        actual = check(*arguments)
        if type(actual) is type(expected) and actual == expected:
            passed += 1
        else:
            failures.append(identifier)
    print(json.dumps(dict(probe="suite", run=run, suite=name, pid=os.getpid(),
                          parent=os.getppid(), passed=passed, failed=failures)), flush=True)
    raise SystemExit(1 if failures or not passed else 0)
