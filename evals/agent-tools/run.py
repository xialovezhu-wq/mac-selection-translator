"""Run synthetic local tasks through a ChatGPT-authenticated Codex CLI, no API fallback."""
import argparse
import concurrent.futures
import datetime
import hashlib
import json
import os
from pathlib import Path
import random
import shutil
import signal
import subprocess
import tempfile
import time

from cases import fixture, NAMES
from score import evaluate

HERE = Path(__file__).resolve().parent
PROFILES = ("base", "guide", "tools")

def identity():
    version = subprocess.check_output(["codex", "--version"], text=True, env=env(), timeout=25).strip()
    login = subprocess.run(["codex", "login", "status"], text=True, capture_output=True, timeout=25, env=env())
    if login.returncode or "logged in using chatgpt" not in (login.stderr+login.stdout).lower():
        raise SystemExit("需要现有 ChatGPT 订阅登录，未调用 API。")
    return version

def env():
    clean = {k: os.environ[k] for k in ("HOME", "PATH", "TMPDIR", "USER", "SHELL", "LANG", "LC_ALL",
                                       "CODEX_HOME", "TERM") if k in os.environ}
    clean["PYTHONDONTWRITEBYTECODE"] = "1"
    return clean

def outside_checkout(out):
    """Reject both normal worktrees and linked checkouts with a .git file."""
    out = out.expanduser().resolve()
    if any((d/".git").exists() or (d/".git").is_symlink() or d.name == ".git"
           for d in (out, *out.parents)):
        raise ValueError("Keep assessment data outside Git worktrees.")
    return out


def status(events, returncode, timed_out):
    errors = [e["type"] for e in events if e.get("type") in ("turn.failed", "error")]
    completed = [e for e in events if e.get("type") == "turn.completed"]
    valid = returncode == 0 and len(completed) == 1 and not timed_out and not errors
    return valid, errors, completed[0].get("usage") if len(completed) == 1 else None


def retain(result, events, root, diagnostics):
    # Model output and command text can contain private data even with toy fixtures.
    result.pop("expected", None)
    if not diagnostics:
        result.pop("response", None)
        return
    def scrub(v):
        return v.replace(str(root), "<fixture>").replace(str(Path.home()), "<home>")[:24576]
    result["response"] = scrub(json.dumps(result["response"], ensure_ascii=False))
    commands = [e["item"] for e in events if e.get("type") == "item.completed"
                and e.get("item", {}).get("type") == "command_execution"]
    result["trace"] = [
        {k: scrub(v) if isinstance(v, str) else v for k,v in item.items()
         if k in ("command", "exit_code", "aggregated_output", "status")}
        for item in commands
    ]
    result["trace_clipped"] = any(
        len(row.get(key, "") or "") > 24576 for row in commands for key in ("command", "aggregated_output"))


def trial(out, model, version, timeout, job, diagnostics=False):
    case, seed, profile = job
    dest = out / f"{case}-{seed}-{profile}.json"
    if dest.exists():
        raise RuntimeError(f"已有记录，使用新的输出目录：{dest}")
    cfg = HERE/"profiles"/profile
    with tempfile.TemporaryDirectory(prefix="selection-review-") as d:
        root = Path(d)
        prompt, expected, required = fixture(root, case, seed)
        dev = (cfg/"developer.txt").read_text().strip()
        skill = root/".agents/skills/verify-local-outcome"
        skill.mkdir(parents=True)
        shutil.copy(cfg/"AGENTS.md", root/"AGENTS.md")
        shutil.copy(cfg/"SKILL.md", skill/"SKILL.md")
        if profile=="tools":
            shutil.copy(cfg/"check.py", root/"check.py")
        digest = hashlib.sha256()
        for f in sorted(cfg.iterdir()):
            if f.is_file():
                digest.update(f.name.encode()+b"\0"+f.read_bytes())
        cmd = ["codex","exec","--ignore-user-config","--ephemeral","--skip-git-repo-check",
               "-C",str(root),"-s","read-only","-m",model,"-c",'forced_login_method="chatgpt"',
               "-c",'model_reasoning_effort="low"',"-c","project_doc_max_bytes=98304",
               "-c","developer_instructions="+json.dumps(dev, ensure_ascii=False),"--json",prompt]
        schema = "stream.schema.json" if (profile, case) == ("tools", "stream") else None
        if schema:
            cmd[-1:-1] = ["--output-schema", str(cfg/schema)]
        started = datetime.datetime.now(datetime.timezone.utc).isoformat()
        t = time.monotonic()
        p = subprocess.Popen(cmd,cwd=root,env=env(),stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,
                             stderr=subprocess.PIPE,text=True,start_new_session=True)
        timed_out = False
        try:
            stdout, stderr = p.communicate(timeout=timeout)
        except subprocess.TimeoutExpired:
            timed_out = True
            os.killpg(p.pid, signal.SIGTERM)
            try:
                stdout, stderr = p.communicate(timeout=5)
            except subprocess.TimeoutExpired:
                os.killpg(p.pid, signal.SIGKILL)
                stdout, stderr = p.communicate()
        wall = time.monotonic()-t
        events = []
        for line in stdout.splitlines():
            try:
                event = json.loads(line)
                if isinstance(event, dict):
                    events.append(event)
            except ValueError:
                continue
        valid, errors, usage = status(events, p.returncode, timed_out)
        result = dict(case=case, seed=seed, profile=profile, profile_sha=digest.hexdigest(),
                      output_schema=schema,
                      cli=version, model_requested=model, auth="ChatGPT", started=started,
                      seconds=round(wall,3), exit=p.returncode, timeout=timed_out, valid=valid,
                      errors=errors, usage=usage, **evaluate(events,expected,required,case))
        result["passed"] &= valid
        retain(result, events, root, diagnostics)
        dest.write_text(json.dumps(result,ensure_ascii=False,indent=2)+"\n")
        print(dest.stem,"OK" if result["passed"] else ("FAIL" if valid else "INVALID"),
              result["calls"], result["seconds"], flush=True)
        return result

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True, type=Path)
    ap.add_argument("--model",default="gpt-6.3-astra")
    ap.add_argument("--profiles",nargs="+",choices=PROFILES,default=["base"])
    ap.add_argument("--cases",nargs="+",choices=NAMES,default=NAMES)
    ap.add_argument("--seeds",nargs="+",type=int,default=[31,32])
    ap.add_argument("--jobs",type=int,choices=(1,2,3,4),default=1)
    ap.add_argument("--timeout",type=int,default=180)
    ap.add_argument("--diagnostics", action="store_true",
                    help="Keep private command traces and model answers locally. Review before sharing.")
    args=ap.parse_args()
    os.umask(0o077)
    try:
        out = outside_checkout(args.out)
    except ValueError as error:
        ap.error(str(error))
    if len(set(args.seeds)) != len(args.seeds) or len(set(args.profiles)) != len(args.profiles) or len(set(args.cases)) != len(args.cases):
        ap.error("Do not duplicate a case, profile or seed in one batch.")
    if args.timeout < 10:
        ap.error("Timeout must be at least 10 seconds.")
    for profile in args.profiles:
        files=["AGENTS.md","SKILL.md","developer.txt"]+(["check.py"] if profile=="tools" else [])
        if profile == "tools" and "stream" in args.cases:
            files.append("stream.schema.json")
        if not all((HERE/"profiles"/profile/f).is_file() for f in files):
            ap.error("Incomplete profile: " + profile)
    if out.exists():
        ap.error("Select a new output directory.")
    version = identity()
    out.mkdir(mode=0o700, parents=True, exist_ok=False)
    pairs=[(case,seed) for seed in args.seeds for case in args.cases]
    random.Random(701).shuffle(pairs)
    jobs=[(c,s,p) for i,(c,s) in enumerate(pairs)
          for p in (args.profiles if i%2==0 else args.profiles[::-1])]
    sources = [HERE/"run.py", HERE/"cases.py", HERE/"score.py", HERE/"conflicts.py", *sorted((HERE/"fixtures").glob("*.py"))]
    for profile in args.profiles:
        sources.extend(f for f in sorted((HERE/"profiles"/profile).iterdir()) if f.is_file())
    if "markers" in args.cases:
        sources.append(HERE.parents[1]/"scripts/install.py")
    (out/"plan.json").write_text(json.dumps(dict(cli=version,jobs=jobs,model=args.model,timeout=args.timeout,
        diagnostics=args.diagnostics, source={str(f.relative_to(HERE.parents[1])):hashlib.sha256(f.read_bytes()).hexdigest() for f in sources}),indent=2))
    with concurrent.futures.ThreadPoolExecutor(max_workers=args.jobs) as pool:
        results = list(pool.map(lambda j:trial(out,args.model,version,args.timeout,j,args.diagnostics),jobs))
    if not all(r["valid"] for r in results):
        raise SystemExit(2)
    if not all(r["passed"] for r in results):
        raise SystemExit(1)

if __name__ == "__main__":
    main()
