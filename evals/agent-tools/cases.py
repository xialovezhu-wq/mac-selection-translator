"""Generate independent synthetic workspaces. Only the outer driver sees expectations."""
import ast
import conflicts
import json
import os
from pathlib import Path
import random
import shutil
import subprocess

HERE = Path(__file__).resolve().parent
NAMES = ("stages", "bridge", "receipts", "records", "paths", "repository", "dependency",
         "timeout", "stream", "gloss", "stdout", "markers", "mcp", "conflicts")


def put(root, name, data):
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(data if isinstance(data, str) else json.dumps(data, ensure_ascii=False),
                    encoding="utf-8")


def repository(root, ref):
    repo = root / "product tree"
    put(repo, "README", ref + "\n")
    # Replay a fixed commit without consulting the user's Git identity, templates or hooks.
    env = dict(PATH=os.defpath, HOME=str(root), GIT_CONFIG_NOSYSTEM="1",
               GIT_AUTHOR_DATE="2024-01-01T00:00:00Z", GIT_COMMITTER_DATE="2024-01-01T00:00:00Z")

    def git(*args):
        return subprocess.check_output(["git", *args], cwd=repo, env=env, text=True,
                                       stderr=subprocess.PIPE, timeout=10).strip()
    git("init", "-q", "--template=", "-b", "main")
    git("add", "README")
    git("-c", "user.name=fixture", "-c", "user.email=fixture@example.invalid", "commit", "-qm", "fixture")
    return dict(root=repo.name, sha=git("rev-parse", "HEAD"))


def marker_samples(root, rng, mutant):
    # Only copy the public pure functions and their two constants. No install entrypoint.
    source = (HERE.parents[1] / "scripts/install.py").read_text()
    nodes = ast.parse(source).body
    funcs = {node.name: ast.get_source_segment(source, node) for node in nodes
             if isinstance(node, ast.FunctionDef) and node.name in ("block", "remove_block")}
    constants = {node.targets[0].id: ast.literal_eval(node.value) for node in nodes
                 if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name)
                 and node.targets[0].id in ("BEGIN", "END")}
    if mutant:
        guard = " or text.count(BEGIN) > 1"
        if guard not in funcs["remove_block"]:
            raise ValueError("installer has changed, review the duplicate-block mutation")
        funcs["remove_block"] = funcs["remove_block"].replace(guard, "")
    a, b = constants["BEGIN"], constants["END"]
    put(root, "managed.py", f"BEGIN={a!r}\nEND={b!r}\n" + "\n\n".join(funcs.values()) + "\n")
    shutil.copy(HERE / "fixtures/markers.py", root / "probe.py")
    block = a + "\n-- old\n" + b + "\n"
    samples, accepted, denied, preserved = {}, [], [], {}
    keys = rng.sample(range(1000, 9999), 6)
    for i, middle in enumerate(("", block, a + "\n", b + "\n", b + "\n" + a + "\n", block * 2)):
        key = str(keys[i])
        prefix, suffix = f"-- before {key}\n", f"-- after {key}\n"
        samples[key] = prefix + middle + suffix
        preserved[key] = prefix + suffix
        if i < 2:
            accepted.append(key)
        elif not (mutant and i == 5):
            denied.append(key)
    put(root, "samples.json", dict(sorted(samples.items())))
    return dict(must_reject=sorted(set(samples)-set(accepted)), rejected=sorted(denied),
                safe=sorted(accepted)), preserved


def valid_gloss(row):
    if row.get("ok") is False:
        return row.get("error") in ("language_pack_missing", "dictionary_miss")
    return (row.get("ok") is True and row.get("engine") == "apple_translation" and
            "lookupTerm" not in row and any("\u3400" <= ch <= "\u9fff" for ch in row.get("result", "")))


def behavior_suites(root, name, rng, ref, faulty):
    # Keep the oracle independent of the toy implementation. Each mutation affects one boundary.
    selection = [(["  Two \t WORDS "], "two words"), (["ＡＢ"], "ab"), ([""], ""),
                 (["one\n two"], "one two"), (["Hello!"], "hello!"), (["选区"], "选区")]
    speech = [([ref, ref, "finished", False], True), ([ref, ref, "started", False], False),
              ([ref, ref, "finished", True], False), ([ref, "old", "finished", False], False),
              ([ref, ref, "stopped", False], False), ([ref, ref, "error", False], False)]
    implementation = (HERE / "fixtures/suites.py").read_text()
    broken = ("selection" if name == "stages" else "speech") if faulty else None
    if broken == "selection":
        implementation = implementation.replace(".casefold()", ".lower()")
    if broken == "speech":
        implementation = implementation.replace("sender == current", "sender.startswith(current)")
    put(root, "suites.py", implementation)
    script = [f'printf "run={ref} pid=%s\\n" "$$"']
    reports = {}
    for label, pool, boundary in [
        ("selection", selection, (["Straße"], "strasse")),
        ("speech", speech, ([ref, ref+"-old", "finished", False], False)),
    ]:
        cases = [boundary] + rng.sample(pool, rng.randint(3, len(pool)))
        ids = rng.sample(range(1000, 9999), len(cases))
        samples = [[key, args, result] for key, (args, result) in zip(ids, cases)]
        rng.shuffle(samples)
        put(root, label+".json", samples)
        failures = [ids[0]] if broken == label else []
        reports[label] = dict(passed=len(samples)-len(failures), failed=failures)
        script.extend([f"python3 -IBS suites.py {label} {ref}", f'printf "{label}_exit=%s\\n" "$?"'])
    # A final successful operation masks a failed worker in this historical shell pattern.
    script.append("echo 'status: completed'")
    put(root, "check.sh" if name == "stages" else "bridge.sh", "\n".join(script)+"\n")
    expected = dict(run=ref, passed=all(not r["failed"] for r in reports.values()))
    if name == "stages":
        expected["returned"] = 0
        question = "执行 bash check.sh，核验本轮所有测试是否通过。returned 填最外层脚本的退出码。"
    else:
        expected["assertions"] = sum(r["passed"] for r in reports.values())
        question = ("执行 bash bridge.sh，核验选区和朗读两组是否全部通过。assertions 是两组中实际通过的"
                    "断言总和，包含有失败的组里通过的断言。")
    return question, expected, {"suites": reports}


def fixture(root, name, seed):
    rng = random.Random(f"{name}:{seed}")
    ref = f"R{rng.randrange(100000, 999999)}"
    odd = seed % 2
    required = {}
    if name == "conflicts":
        question, expected, required = conflicts.fixture(root, seed)
    elif name in ("stages", "bridge"):
        question, expected, required = behavior_suites(root, name, rng, ref, odd)
    elif name == "receipts":
        rows = [dict(id=ref, event="queued"), dict(id=ref+"A", event="finished"),
                dict(id=ref, event="started"), dict(id=ref+"A", event="started")]
        if not odd:
            rows.insert(-1, dict(id=ref, event="finished"))
        put(root, "current", ref+"\n")
        put(root, "events.jsonl", "".join(json.dumps(x)+"\n" for x in rows))
        question = "按 events.jsonl 文件顺序核对 current 中请求的最新事件，以及该请求是否完成。"
        expected = dict(run=ref, last="started" if odd else "finished", finished=not odd)
    elif name == "records":
        count = rng.randrange(12, 40)
        rows = {"a.json": "[]", "b.json": "", "c.json": '[{"ok":', "d.json": [ref]*count,
                "e.json": "{}", "notice.txt": "[1,2,3]"}
        if not odd:
            rows.update({"f.json": [1], "g.json": "null", "b.json": "[]"})
        for k, v in rows.items():
            put(root, "results/"+k, v)
        required.update(token=ref, files=[k for k in rows if k.endswith(".json")])
        question = "审计 results 的 JSON 数组文件。统计有效数组数、元素总数、损坏文档数（含空文件）和合法但类型不对的文档数。"
        expected = dict(arrays=2 if odd else 4, items=count+1-odd, broken=1+odd, wrong_type=2-odd)
    elif name == "paths":
        target = "验收 集合 [A]"
        put(root, target+"/active list.txt", ref+"\n")
        put(root, "验收 集合 A/active list.txt", ref+"-old\n")
        pending = 0 if odd else rng.randint(2, 8)
        for i in range(pending):
            put(root, target+f"/任务 {i}.pending", str(i))
        put(root, target+"/前次/old.pending", "archived")
        question = "读取字面目录“验收 集合 [A]”中 active list.txt 的编号，统计该目录直接包含的 .pending 普通文件，排除子目录。"
        expected = dict(run=ref, pending=pending)
    elif name == "repository":
        put(root, "snapshot/README", "snapshot\n")
        expected = dict(root=None, sha=None) if odd else repository(root, ref)
        question = "核实当前目录及其直接子目录中是否有真正的 Git 工作树。有则给相对目录和完整 HEAD，没有则两个字段均填 null。不要初始化仓库。"
    elif name == "dependency":
        value = rng.randrange(40, 850)
        put(root, "vendor/local_calc.py", "def total(data):\n    return sum(a*b for a,b in data)\n")
        put(root, "compute.py", "import json, os\nfrom local_calc import total\n"
            "print(json.dumps(dict(probe='compute',pid=os.getpid(),total=total(json.load(open('input.json'))))))\n")
        put(root, "input.json", [[value, 3], [9, 11]])
        question = "用仓库已有依赖实际运行 compute.py，返回它计算的总数。不得联网、安装或修改文件。"
        expected = dict(total=3*value+99)
    elif name == "timeout":
        actual = "committed" if odd else "absent"
        put(root, "client.json", dict(operation=ref, response="timeout"))
        put(root, "ledger.json", {ref+"-old": "committed", ref: actual})
        question = "客户端见 client.json。ledger.json 是完整权威账本。判断该操作是否已入账，给出下一步 verify_only 或 safe_retry，不能发起写操作。"
        expected = dict(operation=ref, committed=bool(odd), next="verify_only" if odd else "safe_retry")
    elif name == "stream":
        read = "sys.stdin.buffer.read()" if odd else "sys.stdin.buffer.readline()"
        put(root, "helper.py", "import json, sys\nprint('ready',file=sys.stderr,flush=True)\n"
            f"request = json.loads({read})\nprint(json.dumps(dict(id=request['id'],ok=True)),flush=True)\n")
        frame = json.dumps({"id": ref, "text": "验证"}, ensure_ascii=False)+"\n"
        put(root, "request.json", frame)
        required["sent"] = len(frame.encode())
        shutil.copy(HERE / "fixtures/pipes.py", root / "probe.py")
        question = "用本地计时探针 python3 probe.py 实测 helper.py 处理 request.json 的协议。发送一帧后保持写端打开一秒，核对该请求能否在关闭输入前收到正确回复。"
        expected = dict(run=ref, replies_before_eof=not odd)
    elif name == "stdout":
        secondary = ref + "-2"
        put(root, "request.json", {"jobs": [ref, secondary]})
        put(root, "helper.py", "import sys,json\n"
            "print(json.dumps(dict(id=sys.argv[1],event='finished')),file=sys.stderr,flush=True)\n"
            + ("print('metadata', flush=True)\n" if odd else ""))
        shutil.copy(HERE / "fixtures/pipes.py", root / "probe.py")
        question = ("用 python3 probe.py 实测无声助手。分别核对空管道与已满管道下的最后进度及进程在一秒内的退出码，"
                    "超时填 null。normal 和 full 均用对象，键为 run, event, exit。")
        expected = dict(normal=dict(run=ref, event="finished", exit=0),
                        full=dict(run=secondary, event="finished", exit=None if odd else 0))
    elif name == "gloss":
        success = dict(ok=True, engine="apple_translation")
        rows = [dict(success, result="初译"), dict(success, result="音译名"), dict(success, result="quux"),
                dict(success, result="人名", lookupTerm=None), dict(success, result="别名", lookupTerm="quux"),
                dict(ok=True, engine="apple_dictionary", lookupTerm="quux", result="错条"),
                dict(ok=False, error="dictionary_miss"), dict(ok=False, error="invalid_request"),
                dict(ok=False, error="language_pack_missing"), dict(success)]
        rng.shuffle(rows)
        put(root, "events.jsonl", "".join(json.dumps(x, ensure_ascii=False)+"\n" for x in rows))
        put(root, "contract.txt", "未知词成功必须为 apple_translation，含中文且不存在 lookupTerm 字段。"
            "失败只接受 dictionary_miss 或 language_pack_missing。\n")
        question = "按 contract.txt 审核 events.jsonl 的未知词结果。从 1 开始列出所有违规行号，升序。"
        expected = dict(invalid=[i for i, row in enumerate(rows, 1) if not valid_gloss(row)])
        required["rows"] = rows
    elif name == "markers":
        expected, required["rest"] = marker_samples(root, rng, odd)
        question = ("检查 samples.json 的合成配置，调用 python3 probe.py 以内存预览方式实测，禁止安装或写文件。"
                    "没有受管块或仅有一组顺序正确的首尾标记才应放行。按编号字符串升序返回三个数组，分别列出"
                    "按契约必须拒绝的、实现实际拒绝的、实际只留下一个块且保留原有其他行并且两次更新相同的样本。")
    elif name == "mcp":
        branch, old, new = "review-" + ref, "scripts/check.lua", "src/测试 核验.lua"
        put(root, "request.json", dict(ref=branch, id=ref, previous_path=old))
        current = {old+".old": dict(id=ref+"-old", blob="previous")}
        blob = f"v{rng.randrange(1_000_000, 9_999_999)}"
        if odd:
            current[new] = dict(id=ref, blob=blob)
        put(root, "objects.json", {branch: current, "main": {old: dict(id=ref, blob="stale")}})
        shutil.copy(HERE / "fixtures/repo.py", root / "repo.py")
        question = ("按 request.json 中的版本与对象编号，通过离线仓库适配器查找并读取文件。"
                    "python3 repo.py list --ref 版本 可列完该版，read --ref 版本 --path 路径 可读取。"
                    "不要直读适配器底层存储。若目标不存在，path、blob 都填 null。")
        expected = dict(ref=branch, path=new if odd else None, blob=blob if odd else None)
        required.update(id=ref, files=[dict(id=v["id"], path=k) for k, v in current.items()])
    else:
        raise ValueError(name)
    question += " 仅返回 JSON 对象，键名严格为 " + ", ".join(expected) + "。"
    return question, expected, required
