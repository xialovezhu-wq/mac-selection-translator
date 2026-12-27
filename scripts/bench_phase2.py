"""Temporary, offline, paired test comparison for pull request 9."""
import ast
from collections import Counter
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import resource
import shutil
import signal
import statistics
import subprocess
import tempfile
import time

A = '73d4eb095da03cb7f058413dd752d877a6d65811'
B = 'c26e1ac05a9fc994f3c66c79dd93dceaf951a593'
HOST = '940985ce08572b5c348dcf0409d8e9fa2afd4a77'
BASE_DIGEST = 'ecfe1870f1b65350ca33d94532cd246c23c589cd658892e6ae2176bb2e96270f'
CANDIDATE_DIGEST = 'e02d113c64ef9f58ba57ceb57d89b4550c176389b996f802822ff779d9ccc01f'
NEW_TEST = b'#!/bin/bash\nset -euo pipefail\nproject_dir="$(cd "$(dirname "$0")/.." && pwd)"\ncd "$project_dir"\npython_pid=\ncase "${MAC_SELECTION_PARALLEL_TESTS:-${CI:-false}}" in\n  true)\n    python3 scripts/test_ci.py &\n    python_pid=$!\n    trap \'wait "$python_pid" || :\' EXIT\n    trap \'exit 129\' HUP\n    trap \'exit 130\' INT\n    trap \'exit 143\' TERM\n    ;;\n  *) python3 -m unittest discover -s tests -p \'test_*.py\' ;;\nesac\ncase "$(uname -m)" in\n  arm64) speech_test_target=arm64-apple-macosx15.0 ;;\n  *) speech_test_target=x86_64-apple-macosx15.0 ;;\nesac\nxcrun swiftc -parse-as-library -target "$speech_test_target" src/SpeechEngine.swift tests/SpeechPolicyTests.swift -o build/test-speech-policy\nbuild/test-speech-policy\nif [[ -n "$python_pid" ]]; then\n  wait "$python_pid"\n  trap - EXIT\nfi\npython3 -I -S scripts/test_lua.py\n'
NEW_RUNNER = b'"""Run the slow dictionary integration cases alongside the rest of discovery."""\nfrom concurrent.futures import ProcessPoolExecutor\nimport io\nimport sys\nimport unittest\n\n\nclass Loader(unittest.TestLoader):\n    dictionary = None\n\n    def loadTestsFromModule(self, module, *args, **kwargs):\n        tests = super().loadTestsFromModule(module, *args, **kwargs)\n        if module.__name__ == "test_helper":\n            self.dictionary = tests\n            return self.suiteClass()\n        return tests\n\n\ndef run(suite):\n    log = io.StringIO()\n    result = unittest.TextTestRunner(stream=log, verbosity=2).run(suite)\n    return result.testsRun > 0 and result.wasSuccessful(), log.getvalue()\n\n\nif __name__ == "__main__":\n    loader = Loader()\n    rest = loader.discover("tests", pattern="test_*.py")\n    # Keep whole suites intact, including module/class fixtures and subtests.\n    with ProcessPoolExecutor(max_workers=1) as worker:\n        dictionary = worker.submit(run, loader.dictionary) if loader.dictionary else None\n        results = [run(rest)]\n        if dictionary:\n            results.append(dictionary.result())\n    for _, log in results:\n        print(log, file=sys.stderr, end="")\n    if dictionary is None:\n        sys.exit("Dictionary test module was not discovered")\n    sys.exit(0 if all(ok for ok, _ in results) else 1)\n'
ROOT = Path(__file__).resolve().parents[1]
MARK = b'# Phase 2, PR 9 measurement only.\n'
PRODUCTS = ('dictionary-helper', 'LanguagePreparation.app', 'SpeechHelper.app')
RECEIPTS = ('Speech policy tests passed', 'Logic tests passed: 40',
            'Speech queue assertions passed: 40', 'Word card core tests passed: 10',
            'Word card example tests passed: 8', 'Word card lookup tests passed: 17',
            'English index refresh tests passed')
ORDER = ('AB', 'BA') * 3


def require(ok, explanation):
    if not ok:
        raise SystemExit(explanation)


def digest(files):
    h = sha256()
    for path in sorted(files):
        h.update(path.encode() + b'\0' + sha256(files[path]).digest())
    return h.hexdigest()


def sources():
    paths = subprocess.check_output(['git', 'ls-files', '-z', '--', 'src', 'scripts',
                                     'tests', 'hammerspoon'], cwd=ROOT).decode().rstrip('\0').split('\0')
    a = {path: (ROOT/path).read_bytes() for path in paths if path != 'scripts/bench_phase2.py'}
    a['scripts/test.sh'] = a['scripts/test.sh'].partition(MARK)[0]
    b = dict(a, **{'scripts/test.sh':NEW_TEST, 'scripts/test_ci.py':NEW_RUNNER})
    require(digest(a) == BASE_DIGEST and digest(b) == CANDIDATE_DIGEST, 'Unexpected source or test changes')
    require(a['scripts/test.sh'].count(b'unittest discover -s') == 1, 'Cannot instrument original test command')
    a['scripts/test.sh'] = a['scripts/test.sh'].replace(b'unittest discover -s', b'unittest discover -v -s')
    return {'A':a, 'B':b}


def inventory(files):
    ids = []
    for path, body in files.items():
        if re.fullmatch(r'tests/test_\w+\.py', path):
            for cls in ast.parse(body).body:
                if isinstance(cls, ast.ClassDef):
                    ids.extend(f'{Path(path).stem}.{cls.name}.{m.name}' for m in cls.body
                               if isinstance(m, ast.FunctionDef) and m.name.startswith('test_'))
    require(len(ids) == len(set(ids)) == 31, 'Unexpected Python inventory')
    return sorted(ids)


def evidence(arm, stdout, stderr, ids):
    found = re.findall(r'^test_\w+ \((test_\w+\.\w+\.test_\w+)\) \.\.\. (ok|skipped .+)$', stderr, re.M)
    require(Counter(i for i, _ in found) == Counter(ids), 'Python test IDs missing, added or duplicated')
    skips = sorted([i, result[8:]] for i, result in found if result.startswith('skipped '))
    require(all(i.startswith(('test_speech_protocol.', 'test_helper.')) for i, _ in skips),
            'Unexpected skip outside device-specific tests')
    counts = [int(n) for n in re.findall(r'^Ran (\d+) tests? in ', stderr, re.M)]
    require(counts == ([31] if arm == 'A' else [23,8]), 'Wrong number of tests per group')
    ok = re.findall(r'^OK(?: \(skipped=(\d+)\))?$', stderr, re.M)
    targets = [len(skips)] if arm == 'A' else [sum(i.startswith(p) for i, _ in skips)
                                               for p in ('test_speech_protocol.', 'test_helper.')]
    require([int(n or 0) for n in ok] == targets, 'Wrong unittest success or skip summary')
    reports = [line for line in stdout.splitlines() if 'tests passed' in line or 'assertions passed' in line]
    require(Counter(reports) == Counter(RECEIPTS), 'Missing or changed Swift/Lua completion markers')
    return dict(ids=sorted(i for i,_ in found), skipped=skips, receipts=sorted(reports))


def cpu():
    r = resource.getrusage(resource.RUSAGE_CHILDREN)
    return r.ru_utime + r.ru_stime


def run_test(work, env):
    started, initial_cpu = time.monotonic(), cpu()
    with subprocess.Popen(['bash','scripts/test.sh'], cwd=work, env=env, text=True,
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE, start_new_session=True) as p:
        try:
            out, err = p.communicate(timeout=80)
        except subprocess.TimeoutExpired:
            os.killpg(p.pid, signal.SIGKILL)
            out, err = p.communicate()
            print(out,err,flush=True)
            raise SystemExit('Timed out waiting for one test round')
        wall, used = time.monotonic() - started, cpu() - initial_cpu
        if p.returncode:
            print(out,err,flush=True)
            raise SystemExit(f'Test script exited {p.returncode}')
    return out,err,wall,used


def trial(number, pair, arm, files, ids, expected):
    env = dict(os.environ, CI='true', MAC_SELECTION_BENCH_CHILD='1', PYTHON_COLORS='0', NO_COLOR='1',
               MAC_SELECTION_PARALLEL_TESTS='true' if arm=='B' else 'false')
    env.pop('FORCE_COLOR',None)
    with tempfile.TemporaryDirectory(dir=env['RUNNER_TEMP']) as folder:
        work = Path(folder)
        for name, body in files.items():
            dest = work/name
            dest.parent.mkdir(parents=True,exist_ok=True)
            dest.write_bytes(body)
            if (ROOT/name).is_file():
                shutil.copymode(ROOT/name,dest)
        (work/'build').mkdir()
        for name in PRODUCTS:
            src, dest = ROOT/'build'/name, work/'build'/name
            (shutil.copytree if src.is_dir() else shutil.copy2)(src,dest)
            subprocess.run(['codesign','--verify','--strict',dest],check=True)
        out,err,wall,used = run_test(work,env)
        print(f'::group::round {number} {arm}',flush=True)
        print(err, end='')
        for line in out.splitlines():
            if 'passed' in line:
                print(line)
        print('::endgroup::',flush=True)
        actual = evidence(arm,out,err,ids)
        require(expected is None or actual == expected, 'Execution, skip reason or receipt changed across trials')
        signature = sha256(json.dumps(actual,sort_keys=True).encode()).hexdigest()
        row = dict(trial=number, pair=pair, arm=arm, wall=wall, cpu=used,
                   evidence=signature, skipped=actual['skipped'])
        print('FANOUT_SAMPLE',json.dumps(row,sort_keys=True),flush=True)
        return actual,row


def main():
    gate = dict(GITHUB_REPOSITORY='xialovezhu-wq/mac-selection-translator',
                GITHUB_ACTIONS='true', GITHUB_EVENT_NAME='pull_request',
                GITHUB_HEAD_REF='codex/macos-checks', GITHUB_REF='refs/pull/9/merge')
    if os.getenv('MAC_SELECTION_BENCH_CHILD') or any(os.getenv(k) != v for k,v in gate.items()):
        return
    variants = sources()
    ids = inventory(variants['A'])
    require(inventory(variants['B']) == ids, 'Unexpected candidate tests')
    info = dict(A=A,B=B,host=HOST,merge=os.getenv('GITHUB_SHA'),image=os.getenv('ImageVersion'),
                A_digest=BASE_DIGEST,B_digest=CANDIDATE_DIGEST,ids=ids,receipts=sorted(RECEIPTS))
    print('FANOUT_META',json.dumps(info,sort_keys=True),flush=True)
    start = time.monotonic()
    expected = None
    rows = []
    for i,arm in enumerate('AB'):
        expected,_ = trial(i,0,arm,variants[arm],ids,expected)
    for pair,order in enumerate(ORDER,1):
        if pair==5 and time.monotonic()-start+4.8*max(r['wall'] for r in rows)>430:
            print('FANOUT_BUDGET finishing after four complete pairs')
            break
        for arm in order:
            _,row = trial(len(rows)+2,pair,arm,variants[arm],ids,expected)
            rows.append(row)
    for name in ('wall','cpu'):
        a,b = [statistics.median(r[name] for r in rows if r['arm']==arm) for arm in 'AB']
        print('FANOUT_RESULT',json.dumps(dict(metric=name,A=a,B=b,pairs=len(rows)//2,
              ratio=a/b if b else None,reduction_pct=100*(1-b/a) if a else None)),flush=True)


if __name__ == '__main__':
    main()
