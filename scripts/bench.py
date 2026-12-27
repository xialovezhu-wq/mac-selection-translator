"""Temporary paired measurements for mac-selection-translator PR 9 only."""
import ast
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import resource
import shutil
import statistics
import subprocess
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
BASE = '9ce0e227c789902ace57dbb9dff97b4ec967e247'
FINGERPRINT = '347e7d886d31e53cdb7a568293207ec2adfe8f150ac3a9042c7ed2e195030c58'
MARK = b'# Temporary paired comparison for PR 9 only.\n'
RECEIPTS = ('Speech policy tests passed', 'Logic tests passed: 40',
            'Speech queue assertions passed: 40', 'Word card core tests passed: 10',
            'Word card lookup tests passed: 10', 'English index refresh tests passed')
STEPS = ('python', 'policy_compile', 'policy_run', 'lua')
PAIRS = ('AB', 'BA', 'AB', 'BA')


def source_files():
    names = subprocess.check_output(['git', 'ls-files', '-z', '--', 'src', 'scripts', 'tests',
                                     'hammerspoon'], cwd=ROOT).decode().rstrip('\0').split('\0')
    files = {name: (ROOT/name).read_bytes() for name in sorted(names) if name != 'scripts/bench.py'}
    files['scripts/test.sh'] = files['scripts/test.sh'].partition(MARK)[0]
    fingerprint = sha256()
    for name, body in files.items():
        fingerprint.update(name.encode() + b'\0' + sha256(body).digest())
    if fingerprint.hexdigest() != FINGERPRINT:
        raise SystemExit('Measured sources differ from ' + BASE)
    return files


def test_names(files):
    names = set()
    for path, source in files.items():
        if not re.fullmatch(r'tests/test_\w+\.py', path):
            continue
        for cls in ast.parse(source).body:
            if isinstance(cls, ast.ClassDef):
                for method in cls.body:
                    if isinstance(method, ast.FunctionDef) and method.name.startswith('test_'):
                        names.add(f'{Path(path).stem}.{cls.name}.{method.name}')
    if len(names) != 25:
        raise SystemExit('Unexpected Python test inventory')
    return names


def instrument(original, arm):
    # The unmodified 9ce0e22 script is fingerprinted above, before adding the same timers.
    script = original.decode().replace('unittest discover ', 'unittest discover -v ')
    if arm == 'A':
        script = script.replace('xcrun swiftc -parse-as-library', 'xcrun swiftc -O -parse-as-library')
    lines = script.splitlines(keepends=True)
    commands = ('python3 -m unittest ', 'xcrun swiftc ', 'build/test-speech-policy\n',
                'python3 -I -S scripts/test_lua.py')
    timed = ['/usr/bin/time -p ' + line if line.startswith(commands) else line for line in lines]
    if sum(x.startswith('/usr/bin/time -p ') for x in timed) != 4 or 'bench.py' in script:
        raise SystemExit('Unexpected test script or recursive call')
    return ''.join(timed)


def evidence(out, names):
    # Keep the native unittest discovery and runner. Verbose output gives test IDs and skip reasons.
    matches = re.findall(r'^test_\w+ \((test_\w+\.\w+\.test_\w+)\) \.\.\. ', out, re.M)
    if len(matches) != len(names) or set(matches) != names:
        raise SystemExit(f'Test ID mismatch: {sorted(names.symmetric_difference(matches))}')
    skips = sorted(re.findall(r'^test_\w+ \((test_\w+\.\w+\.test_\w+)\) \.\.\. skipped (.+)$', out, re.M))
    expected_ok = f'OK (skipped={len(skips)})' if skips else 'OK'
    if (not re.search(r'^Ran 25 tests in ', out, re.M)
            or out.splitlines().count(expected_ok) != 1
            or any(out.splitlines().count(line) != 1 for line in RECEIPTS)):
        raise SystemExit('Missing, duplicated or inconsistent test report')
    return skips


def cpu():
    r = resource.getrusage(resource.RUSAGE_CHILDREN)
    return r.ru_utime + r.ru_stime


def run_in(work, env, *args):
    start, cpu_start = time.monotonic(), cpu()
    p = subprocess.run(args, cwd=work, env=env, capture_output=False, stdout=subprocess.PIPE,
                       stderr=subprocess.STDOUT, text=True)
    timing = [time.monotonic() - start, cpu() - cpu_start]
    print(p.stdout, end='', flush=True)
    p.check_returncode()
    return timing, p.stdout


def measure(files, names, arm, number):
    env = dict(os.environ, MAC_SELECTION_BUILD_JOBS='1' if arm == 'A' else '2',
               NO_COLOR='1', PYTHON_COLORS='0', MAC_SELECTION_AB_CHILD='1')
    env.pop('FORCE_COLOR', None)
    with tempfile.TemporaryDirectory(dir=env['RUNNER_TEMP']) as tmp:
        work = Path(tmp)
        for name, body in files.items():
            dest = work/name
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(body)
            shutil.copymode(ROOT/name, dest)
        (work/'scripts/test.sh').write_text(instrument(files['scripts/test.sh'], arm))
        print(f'::group::sample {number} {arm}', flush=True)
        build, _ = run_in(work, env, 'bash', 'scripts/build.sh')
        signatures = [run_in(work, env, 'codesign', '--verify', '--strict', 'build/' + product)[0]
                      for product in ('dictionary-helper', 'LanguagePreparation.app', 'SpeechHelper.app')]
        verify = [sum(v) for v in zip(*signatures)]
        tests, out = run_in(work, env, 'bash', 'scripts/test.sh')
        skips = evidence(out, names)
        nested = re.findall(r'^real\s+([\d.]+)\nuser\s+([\d.]+)\nsys\s+([\d.]+)$', out, re.M)
        if len(nested) != 4:
            raise SystemExit(f'Expected four test-stage timings, received {len(nested)}')
        stages = {'build': build, 'verify': verify, 'tests': tests,
                  'total': [sum(v) for v in zip(build, verify, tests)]}
        for name, (wall, user, system) in zip(STEPS, nested):
            stages[name] = [float(wall), float(user) + float(system)]
        print('::endgroup::')
        return dict(trial=number, arm=arm, skipped=skips, stages=stages)


def main():
    gate = {'GITHUB_REPOSITORY': 'xialovezhu-wq/mac-selection-translator',
            'GITHUB_ACTIONS': 'true', 'GITHUB_EVENT_NAME': 'pull_request',
            'GITHUB_HEAD_REF': 'codex/macos-checks', 'GITHUB_REF': 'refs/pull/9/merge'}
    if any(os.getenv(k) != v for k, v in gate.items()) or os.getenv('MAC_SELECTION_AB_CHILD'):
        return
    start = time.monotonic()
    files = source_files()
    names = test_names(files)
    print('BENCH_META', json.dumps(dict(base=BASE, fingerprint=FINGERPRINT,
          merge=os.getenv('GITHUB_SHA'), image=os.getenv('ImageVersion'),
          tests=sorted(names), receipts=RECEIPTS, units=['wall_s', 'child_cpu_s'])), flush=True)
    warm = measure(files, names, 'A', 0)
    print('BENCH_WARM', json.dumps(warm), flush=True)
    rows = []
    for pair, order in enumerate(PAIRS, 1):
        if pair == 4:
            elapsed = time.monotonic() - start
            reserve = 2.2 * max(r['stages']['total'][0] for r in rows)
            if elapsed + reserve > 465:
                print('BENCH_BUDGET', elapsed, reserve, 'using 3 complete pairs', flush=True)
                break
        for arm in order:
            row = measure(files, names, arm, len(rows)+1)
            if row['skipped'] != warm['skipped']:
                raise SystemExit(f"Skip reasons changed: {row['skipped']} vs {warm['skipped']}")
            row['pair'] = pair
            rows.append(row)
            print('BENCH_SAMPLE', json.dumps(row), flush=True)
    print('BENCH_PAIRS', len(rows)//2, 'warm caches; checkout, provisioning and first run excluded')
    for stage in rows[0]['stages']:
        a, b = [[statistics.median(r['stages'][stage][i] for r in rows if r['arm'] == arm)
                 for i in (0, 1)] for arm in 'AB']
        print('BENCH_RESULT', json.dumps(dict(stage=stage, A=a, B=b,
              wall_speedup=a[0]/b[0] if b[0] else None,
              wall_reduction_pct=(1-b[0]/a[0])*100 if a[0] else None)), flush=True)


if __name__ == '__main__':
    main()
