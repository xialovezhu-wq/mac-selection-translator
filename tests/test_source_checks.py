"""Fast offline checks for files that normal tests may never import or execute."""
import ast
import os
from pathlib import Path
import shutil
import subprocess
import unittest
import warnings

ROOT = Path(__file__).resolve().parents[1]
BLOCKING = {"run", "check_output", "check_call", "call"}


def files(ext):
    return sorted(p for directory in ("hammerspoon", "scripts", "src", "tests")
                  for p in (ROOT / directory).rglob("*" + ext) if p.is_file())


def missing_timeout(tree):
    modules, direct = set(), set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            modules.update(a.asname or a.name for a in node.names if a.name == "subprocess")
        if isinstance(node, ast.ImportFrom) and node.module == "subprocess" and not node.level:
            direct.update(a.asname or a.name for a in node.names if a.name in BLOCKING)
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        fn = node.func
        if not ((isinstance(fn, ast.Name) and fn.id in direct) or
                (isinstance(fn, ast.Attribute) and isinstance(fn.value, ast.Name)
                 and fn.value.id in modules and fn.attr in BLOCKING)):
            continue
        timeout = next((k.value for k in node.keywords if k.arg == "timeout"), None)
        if timeout is None:
            yield node.lineno
            continue
        try:
            seconds = ast.literal_eval(timeout)
        except (ValueError, TypeError):
            continue  # An explicit computed deadline needs a runtime test.
        if type(seconds) not in (int, float) or seconds <= 0:
            yield node.lineno


class SourceChecks(unittest.TestCase):
    def test_python_and_subprocess_deadlines(self):
        sources = files(".py")
        self.assertTrue(sources)
        with warnings.catch_warnings():
            warnings.simplefilter("error", SyntaxWarning)
            for path in sources:
                with self.subTest(path=path.relative_to(ROOT)):
                    source = path.read_bytes()
                    compile(source, str(path), "exec")
                    self.assertEqual(list(missing_timeout(ast.parse(source))), [],
                                     "Give synchronous subprocess calls an explicit positive timeout")

    def test_bash_syntax(self):
        scripts = files(".sh")
        self.assertTrue(scripts)
        for path in scripts:
            with self.subTest(path=path.relative_to(ROOT)):
                subprocess.run(["/bin/bash", "-n", path], check=True, timeout=5)

    def test_lua_syntax_without_loading_the_desktop(self):
        sources = files(".lua")
        self.assertTrue(sources)
        lua = next((n for n in ("lua5.5", "lua5.4", "lua5.3", "lua") if shutil.which(n)), None)
        if not lua:
            if os.environ.get("CI") == "true":
                self.fail("CI must run the Lua syntax check")
            self.skipTest("Use standalone Lua for syntax checks. CI also requires it for the Lua suites.")
        probe = 'for _,p in ipairs(arg) do assert(loadfile(p, "t", {})) end; print(#arg)'
        out = subprocess.check_output([lua, "-E", "-e", probe, "-", *sources],
                                      stdin=subprocess.DEVNULL, text=True, timeout=5)
        self.assertEqual(out.strip(), str(len(sources)))


if __name__ == "__main__":
    unittest.main()
