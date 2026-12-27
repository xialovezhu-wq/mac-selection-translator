"""Run the pure Lua suites without requiring a running desktop on CI."""
import os
import re
import shutil
import subprocess
import sys


TESTS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tests")
SUITES = {
    "test_logic.lua": r"Logic tests passed: [1-9][0-9]*",
    "test_speech_logic.lua": r"Speech queue assertions passed: [1-9][0-9]*",
    "test_word_card_core.lua": r"Word card core tests passed: [1-9][0-9]*",
    "test_word_card_examples.lua": r"Word card example tests passed: [1-9][0-9]*",
    "test_word_card_lookup.lua": r"Word card lookup tests passed: [1-9][0-9]*",
}
# Only explicitly reviewed pure suites may run inside the desktop host.
if os.path.isfile(os.path.join(TESTS, "test_english_lookup.lua")):
    SUITES["test_english_lookup.lua"] = r"English index refresh tests passed"
FILES = [os.path.join(TESTS, name) for name in SUITES]


def run(*args):
    try:
        # A long path in Lua diagnostics may be truncated mid-UTF-8 character.
        return subprocess.run(args, stdin=subprocess.DEVNULL, capture_output=True,
                              encoding="utf-8", errors="replace", timeout=5)
    except subprocess.TimeoutExpired:
        raise SystemExit(f"{args[0]} timed out after 5 seconds") from None


def run_suites():
    probe = "assert(utf8 and utf8.len and utf8.codes and utf8.offset and utf8.char)"
    for name in ("lua5.5", "lua5.4", "lua5.3", "lua"):
        if not shutil.which(name):
            continue
        if name == "lua" and run(name, "-E", "-e", probe).returncode:
            continue
        return run(name, "-E", "-e", "for _, path in ipairs(arg) do dofile(path) end", "-", *FILES)
    if os.environ.get("CI") == "true":
        raise SystemExit("Lua tests did not run. CI requires standalone Lua 5.3+.")
    if not shutil.which("hs"):
        raise SystemExit("Lua tests did not run. Install Lua 5.3+ or enable the Hammerspoon CLI (hs).")
    # _cli.args starts with --. The IPC environment routes print to this client.
    code = 'for i=2,#_cli.args do assert(loadfile(_cli.args[i], "t", _ENV))() end'
    return run("hs", "-t", "3", "-n", "-c", code, "--", *FILES)


if __name__ == "__main__":
    result = run_suites()
    print(result.stdout, end="")
    print(result.stderr, file=sys.stderr, end="")
    if result.returncode:
        raise SystemExit(result.returncode)
    for name, report in SUITES.items():
        if not re.search(rf"^{report}$", result.stdout, re.MULTILINE):
            raise SystemExit(f"No successful assertion report from {name}")
