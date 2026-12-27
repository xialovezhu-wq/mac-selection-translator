"""One-off full-build, signature and test comparison on the same PR 17 runner."""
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

HEAD = 'c26e1ac05a9fc994f3c66c79dd93dceaf951a593'
BASE = '43a28febff6114189c742398349edf884db048d8'
FLOW_DIGEST = 'bc4073b223f9f40e72f2bc9dd8933a27dd0f30af13e19afab88521969a666d43'
ARM_DIGEST = {'A': 'a751da7426989ff075ee81e4be132a3d731926a0c030f21f2e0484da8f98ad7d',
              'B': 'e02d113c64ef9f58ba57ceb57d89b4550c176389b996f802822ff779d9ccc01f'}
ROOT = Path(__file__).resolve().parents[1]
SCRIPT = 'scripts/test.sh'
MARK = b'# Temporary full comparison for PR 17 only.\n'
PRODUCTS = ('dictionary-helper', 'LanguagePreparation.app', 'SpeechHelper.app')
RECEIPTS = ('Speech policy tests passed', 'Logic tests passed: 40',
            'Speech queue assertions passed: 40', 'Word card core tests passed: 10',
            'Word card example tests passed: 8', 'Word card lookup tests passed: 17',
            'English index refresh tests passed')
ARMS = {'A': ('1','false'), 'B': ('2','true')}
ORDER = ('AB','AB','BA','AB','BA')  # First A and B warm the same machine, outside the paired medians.
STAGES = ('build','verify','tests','total')


def require(ok, message):
    if not ok:
        raise SystemExit(message)


def digest(files):
    h = sha256()
    for name, body in sorted(files.items()):
        h.update(name.encode() + b'\0' + sha256(body).digest())
    return h.hexdigest()


def variants(files):
    require(digest(files) == ARM_DIGEST['B'], 'Files differ from the candidate')
    a = dict(files)
    a[SCRIPT] = a[SCRIPT].replace(b'unittest discover -s', b'unittest discover -v -s').replace(
        b'xcrun swiftc -parse-as-library', b'xcrun swiftc -O -parse-as-library')
    require(digest(a) == ARM_DIGEST['A'], 'Serial controls have drifted')
    return {'A': a, 'B': files}


def sources():
    workflow = (ROOT/'.github/workflows/macos.yml').read_bytes()
    require(sha256(workflow).hexdigest() == FLOW_DIGEST, 'Unexpected workflow')
    paths = subprocess.check_output(['git','ls-files','-z','--','src','scripts','tests','hammerspoon'],
                                    cwd=ROOT).decode().rstrip('\0').split('\0')
    files = {path:(ROOT/path).read_bytes() for path in paths if path != 'scripts/bench_phase3.py'}
    files[SCRIPT] = files[SCRIPT].partition(MARK)[0]
    return variants(files)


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


def stamp():
    r = resource.getrusage(resource.RUSAGE_CHILDREN)
    return time.monotonic(), r.ru_utime + r.ru_stime


def run(work, env, *args):
    with subprocess.Popen(args, cwd=work, env=env, text=True, stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE, start_new_session=True) as p:
        try:
            out, err = p.communicate(timeout=90)
        except subprocess.TimeoutExpired:
            os.killpg(p.pid,signal.SIGKILL)
            out, err = p.communicate()
            print(out,err,flush=True)
            raise SystemExit(f'Timeout: {args}')
        if p.returncode:
            print(out,err,flush=True)
            raise SystemExit(f'{args} exited {p.returncode}')
        return out,err


def trial(number, pair, arm, files, ids, expected):
    jobs, parallel = ARMS[arm]
    env = dict(os.environ, CI='true', MAC_SELECTION_BENCH_CHILD='1', NO_COLOR='1', PYTHON_COLORS='0',
               MAC_SELECTION_BUILD_JOBS=jobs, MAC_SELECTION_PARALLEL_TESTS=parallel)
    env.pop('FORCE_COLOR',None)
    with tempfile.TemporaryDirectory(dir=env['RUNNER_TEMP']) as directory:
        work = Path(directory)
        for path, body in files.items():
            dest = work/path
            dest.parent.mkdir(parents=True,exist_ok=True)
            dest.write_bytes(body)
            shutil.copymode(ROOT/path,dest)
        require(not (work/'build').exists(), 'Old build directory in sample')
        require(digest({p:(work/p).read_bytes() for p in files}) == ARM_DIGEST[arm], 'Staging drift')
        print(f'::group::full round {number} {arm}',flush=True)
        before = stamp()
        built, messages = run(work,env,'bash','scripts/build.sh')
        compiled = stamp()
        for product in PRODUCTS:
            run(work,env,'codesign','--verify','--strict','build/'+product)
        verified = stamp()
        out,err = run(work,env,'bash',SCRIPT)
        finished = stamp()
        print(built,messages,sep='',end='')
        print(err,end='')
        for line in out.splitlines():
            if 'passed' in line:
                print(line)
        print('::endgroup::',flush=True)
        actual = evidence(arm,out,err,ids)
        require(expected is None or actual == expected, 'Execution, skip reasons or receipts changed')
        require((work/'build/test-speech-policy').is_file(), 'Missing freshly built Swift policy test')
        products = {}
        for product in PRODUCTS:
            path = work/'build'/product
            if product.endswith('.app'):
                path = path/'Contents/MacOS'/product[:-4]
            require(path.is_file() and path.stat().st_size>0, f'Missing product {product}')
            products[product] = sha256(path.read_bytes()).hexdigest()
        stages = {}
        for key, first, last in zip(STAGES,(before,compiled,verified,before),(compiled,verified,finished,finished)):
            stages[key] = {'wall':last[0]-first[0], 'cpu':last[1]-first[1]}
        row = dict(trial=number,pair=pair,arm=arm,stages=stages,source=ARM_DIGEST[arm],
                   signatures=list(PRODUCTS),products=products,skipped=actual['skipped'],
                   evidence=sha256(json.dumps(actual,sort_keys=True).encode()).hexdigest())
        print('FULL_SAMPLE',json.dumps(row,sort_keys=True),flush=True)
        return actual,row


def main():
    gate = dict(GITHUB_ACTIONS='true', GITHUB_REPOSITORY='xialovezhu-wq/mac-selection-translator',
                GITHUB_EVENT_NAME='pull_request', GITHUB_REF='refs/pull/17/merge',
                GITHUB_HEAD_REF='codex/parallel-macos-tests')
    if os.getenv('MAC_SELECTION_BENCH_CHILD') or any(os.getenv(k)!=v for k,v in gate.items()):
        return
    inputs = sources()
    ids = inventory(inputs['B'])
    info = dict(head=HEAD,base=BASE,merge=os.getenv('GITHUB_SHA'),image=os.getenv('ImageVersion'),
                run=os.getenv('GITHUB_RUN_ID'),attempt=os.getenv('GITHUB_RUN_ATTEMPT'),
                workflow=FLOW_DIGEST,digests=ARM_DIGEST,controls=ARMS,ids=ids,receipts=sorted(RECEIPTS))
    print('FULL_META',json.dumps(info,sort_keys=True),flush=True)
    expected, rows = None, []
    for pair, order in enumerate(ORDER):
        for offset, arm in enumerate(order):
            expected,row = trial(pair*2+offset,pair,arm,inputs[arm],ids,expected)
            if pair:
                rows.append(row)
    for stage in STAGES:
        for metric in ('wall','cpu'):
            a,b = [statistics.median(r['stages'][stage][metric] for r in rows if r['arm']==arm) for arm in 'AB']
            print('FULL_RESULT',json.dumps(dict(stage=stage,metric=metric,A=a,B=b,pairs=len(rows)//2,
                   ratio=a/b if b else None,reduction_pct=100*(1-b/a) if a else None)),flush=True)


if __name__=='__main__':
    main()
