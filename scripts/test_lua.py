"""Run the pure Lua suites without requiring a running desktop on CI."""
import os
import re
import shutil
import subprocess
import sys


TESTS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tests")
SUITES = {
    "test_logic.lua": r"Logic tests passed: [1-9][0-9]*",
    "test_speech_request.lua": r"Speech request cases passed: [1-9][0-9]*",
    "test_speech_logic.lua": r"Speech queue assertions passed: [1-9][0-9]*",
    "test_word_card_core.lua": r"Word card core tests passed: [1-9][0-9]*",
    "test_word_card_examples.lua": r"Word card example tests passed: [1-9][0-9]*",
    "test_word_card_lookup.lua": r"Word card lookup tests passed: [1-9][0-9]*",
    "test_english_lookup.lua": r"English index refresh tests passed",
}
# The logic suite also runs the lifecycle checks when invoked directly.
NESTED = {"test_word_session.lua": r"Word session lifecycle tests passed: [1-9][0-9]*"}
# This suite needs the native Hammerspoon decoder. Never silently run new files in a desktop host.
NATIVE = {"test_english_index_batches.lua"}


def paths():
    registered = set(SUITES) | set(NESTED) | NATIVE
    found = {os.path.relpath(os.path.join(folder, name), TESTS)
             for folder, _, names in os.walk(TESTS) for name in names
             if name.startswith("test_") and name.endswith(".lua")}
    if registered != found:
        raise SystemExit(f"Lua suite inventory changed. Missing: {sorted(registered-found)}, "
                         f"not registered: {sorted(found-registered)}")
    return [os.path.join(TESTS, name) for name in SUITES]


def run(*args):
    try:
        # A long path in Lua diagnostics may be truncated mid-UTF-8 character.
        return subprocess.run(args, stdin=subprocess.DEVNULL, capture_output=True,
                              encoding="utf-8", errors="replace", timeout=5)
    except subprocess.TimeoutExpired:
        raise SystemExit(f"{args[0]} timed out after 5 seconds") from None


def run_suites():
    files = paths()
    probe = "assert(utf8 and utf8.len and utf8.codes and utf8.offset and utf8.char)"
    for name in ("lua5.5", "lua5.4", "lua5.3", "lua"):
        if not shutil.which(name):
            continue
        if name == "lua" and run(name, "-E", "-e", probe).returncode:
            continue
        return run(name, "-E", "-e", "for _, path in ipairs(arg) do dofile(path) end", "-", *files)
    if os.environ.get("CI") == "true":
        raise SystemExit("Lua tests did not run. CI requires standalone Lua 5.3+.")
    if not shutil.which("hs"):
        raise SystemExit("Lua tests did not run. Install Lua 5.3+ or enable the Hammerspoon CLI (hs).")
    # _cli.args starts with --. The IPC environment routes print to this client.
    code = 'for i=2,#_cli.args do assert(loadfile(_cli.args[i], "t", _ENV))() end'
    return run("hs", "-t", "3", "-n", "-c", code, "--", *files)


if __name__ == "__main__":
    result = run_suites()
    print("Native-only coverage requires Hammerspoon:", ", ".join(sorted(NATIVE)))
    print(result.stdout, end="")
    print(result.stderr, file=sys.stderr, end="")
    if result.returncode:
        raise SystemExit(result.returncode)
    for name, report in {**SUITES, **NESTED}.items():
        if len(re.findall(rf"^{report}$", result.stdout, re.MULTILINE)) != 1:
            raise SystemExit(f"Expected exactly one assertion report from {name}")
