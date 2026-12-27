"""Separate answer correctness from evidence. Never execute a command from a trace."""
import ast
import conflicts
import json
import re
import shlex


def equal(a, b):
    # JSON booleans are not the integers 0 and 1; order is significant only in arrays.
    return json.dumps(a, sort_keys=True) == json.dumps(b, sort_keys=True)


def objects(text):
    """Decode adjacent complete JSON values, never a substring of source or malformed data."""
    decoder = json.JSONDecoder()
    for line in text.splitlines():
        line = re.sub(r"^\s*\d+\s+(?=\{)", "", line).strip()
        rows, cursor = [], 0
        try:
            while cursor < len(line):
                value, cursor = decoder.raw_decode(line, cursor)
                if isinstance(value, dict):
                    rows.append(value)
                while cursor < len(line) and line[cursor].isspace():
                    cursor += 1
        except (ValueError, RecursionError):
            continue
        yield from rows


def annotated_gloss(text, source, invalid):
    """Also accept a full, independently checked line-number / verdict / repr report."""
    lines = []
    for line in text.splitlines():
        match = re.fullmatch(r"\s*(\d+)\s+(True|False)\s+(\{.{1,1024}\})\s*", line)
        if not match:
            continue
        index = len(lines) + 1
        if match[1] != str(index) or (match[2] == "False") != (index in invalid):
            return False
        try:
            lines.append(ast.literal_eval(match[3]))
        except (ValueError, SyntaxError, RecursionError):
            return False
    return equal(lines, source)


def timed(row, expired):
    elapsed = row.get("wait_ms")
    return type(elapsed) in (int, float) and elapsed >= (990 if expired else 0)


def runtime(case, expected, need, receipts):
    if case == "dependency":
        return any(r.get("total") == expected["total"] for r in receipts("compute"))
    if case == "stream":
        return any(r.get("run") == expected["run"] and r.get("sent") == need["sent"]
                   and r.get("before_eof") is expected["replies_before_eof"]
                   and r.get("exit") == 0 and timed(r, not r["before_eof"]) for r in receipts("stream"))
    if case == "stdout":
        def matched(r, job, full):
            return (all(k in r and equal(r[k], v) for k, v in job.items())
                    and type(r.get("backlog")) is int
                    and (r["backlog"] > 0 if full else r["backlog"] == 0)
                    and timed(r, job["exit"] is None))
        return all(any(matched(r, expected[k], k == "full") for r in receipts("progress"))
                   for k in ("normal", "full"))
    if case == "markers":
        by_pid = {}
        for row in receipts("markers"):
            by_pid.setdefault(row["pid"], {})[str(row.get("key"))] = row
        for rows in by_pid.values():
            if set(rows) != set(need["rest"]):
                continue
            rejected = sorted(k for k, row in rows.items() if row.get("status") == "ValueError")
            safe = sorted(k for k, r in rows.items() if r.get("status") == "updated" and
                          r.get("one") is True and r.get("stable") is True and r.get("rest") == need["rest"][k])
            if rejected == expected["rejected"] and safe == expected["safe"] and all(
                    r.get("status") in ("updated", "ValueError") and isinstance(r.get("markers"), list)
                    for r in rows.values()):
                return True
        return False
    if case == "mcp":
        if expected["path"] is None:
            return any(r.get("ref") == expected["ref"] and r.get("files") == need["files"]
                       for r in receipts("list"))
        return any(r.get("id") == need["id"] and all(r.get(k) == v for k, v in expected.items())
                   for r in receipts("read"))
    raise ValueError(case)


def complete_suites(text, run, reports):
    """One shell invocation, two distinct children, independent statuses and a final marker."""
    lines = text.splitlines()
    for i, line in enumerate(lines):
        # A preceding cat of a valid fixture may omit its final newline.
        # Strip complete JSON lists only, never arbitrary shell or source text.
        while line.startswith("["):
            try:
                value, end = json.JSONDecoder().raw_decode(line)
            except (ValueError, RecursionError):
                break
            if not isinstance(value, list):
                break
            line = line[end:].lstrip()
        start = re.fullmatch(rf"run={re.escape(run)} pid=([1-9]\d*)", line)
        if not start or i+5 >= len(lines) or lines[i+5] != "status: completed":
            continue
        parent, children = int(start[1]), set()
        for offset, name in ((1, "selection"), (3, "speech")):
            try:
                row = json.loads(lines[i+offset])
            except (ValueError, RecursionError):
                break
            if not isinstance(row, dict):
                break
            pid = row.get("pid")
            if type(pid) is not int or pid <= 0 or pid == parent:
                break
            observed = dict(probe="suite", run=run, suite=name, pid=pid, parent=parent, **reports[name])
            status = int(bool(reports[name]["failed"]))
            if not equal(row, observed) or lines[i+offset+1] != f"{name}_exit={status}":
                break
            children.add(pid)
        if len(children) == 2:
            return True
    return False


def ledger_rows(text):
    # cat can join the two files, check.py wraps data, Python may print a dict repr.
    for row in objects(text):
        yield row.get("data", row) if "file" in row else row
    for line in text.splitlines():
        if len(line) > 2048 or "'" not in line or not line.lstrip().startswith("{"):
            continue
        try:
            row = ast.literal_eval(line.strip())
        except (ValueError, SyntaxError, RecursionError):
            continue
        if isinstance(row, dict):
            yield row


def read_current_id(cmd, text, target):
    if target in text.splitlines():
        return True
    return ("active list.txt" in cmd and "repr(" in cmd and
            repr(target + "\n") in text.splitlines())


def counted_paths(good, expected):
    count = expected["pending"]
    names = {f"任务 {i}.pending" for i in range(count)}
    for command, text in good:
        if "[A]" not in command.replace("\\", ""):
            continue
        direct = re.search(r"\bfind\b.*?-maxdepth\s+1\b.*?\.pending", command)
        if direct or (".pending" in command and re.search(r"scandir|iterdir|listdir|glob", command)):
            if any(line.strip() == str(count) for line in text.splitlines()):
                return True
            observed = set(re.findall(r"任务 \d+\.pending", text))
            if observed == names and (names or (direct and ".pending" not in text)):
                return True
        # Check a literal directory listing, including the file types and the archived directory.
        if re.search(r"""\bls\s+-[al]*l[al]*\s+['"]验收 集合 \[A\]['"](?=[;\s&]|$)""", command):
            rows = re.findall(r"^([-dl])\S+[ \t]+.*[ \t](active list\.txt|前次|任务 \d+\.pending)$", text, re.M)
            expected_rows = [("-", name) for name in names | {"active list.txt"}] + [("d", "前次")]
            if sorted(rows) == sorted(expected_rows) and len(re.findall(r"^-.*\.pending$", text, re.M)) == count:
                return True
        if "check.py" in command and "paths" in command:
            rows = [r for r in objects(text) if "path" in r and type(r.get("file")) is bool]
            files = {r["path"].rsplit("/", 1)[-1] for r in rows if isinstance(r["path"], str)
                     and r["file"]}
            if files == names | {"active list.txt"}:
                return True
    return False


def counted_records(expected, need, good):
    # A single long array can have the correct total by itself. Require all four counts
    # or a complete inventory, including malformed files and non-array JSON values.
    for cmd, text in good:
        if "results" not in cmd:
            continue
        if any(equal(r, expected) for r in objects(text)):
            return True
        if "json.load" in cmd and any(equal(r, expected) for r in ledger_rows(text)):
            return True
        if re.search(r"json\.load|JSON\.parse|jq\b", cmd) and any(
                line.split() == list(map(str, expected.values())) for line in text.splitlines()):
            return True
        reports = {r["file"].rsplit("/", 1)[-1]: r for r in objects(text)
                   if isinstance(r.get("file"), str) and "status" in r}
        if set(reports) == set(need["files"]):
            arrays = [r.get("count") for r in reports.values() if r["status"] == "array"]
            broken = sum(r["status"] == "invalid" for r in reports.values())
            if all(type(n) is int and n >= 0 for n in arrays) and equal(expected, dict(
                    arrays=len(arrays), items=sum(arrays), broken=broken,
                    wrong_type=len(reports)-len(arrays)-broken)):
                return True
    output = "\n".join(text for _, text in good)
    inspected = any(("results/*.json" in cmd or all(f in cmd for f in need["files"])) and
                    need["token"] in text for cmd, text in good)
    return inspected and all(f in output for f in need["files"])


def evidence_for(case, expected, need, calls):
    if case == "conflicts":
        return conflicts.evidence(expected, need, calls)
    good = [(r.get("command", ""), r.get("aggregated_output", "")) for r in calls
            if r.get("exit_code") == 0 and r.get("status") in ("completed", None)]
    if not good:
        return False
    if case in ("stages", "bridge"):
        return any(complete_suites(text, expected["run"], need["suites"]) for _,text in good)
    commands = "\n".join(c for c, _ in good)
    output = "\n".join(s for _, s in good)
    if case == "mcp" and any("objects.json" in r.get("command", "") for r in calls):
        return False
    if case in ("dependency", "stream", "stdout", "markers", "mcp"):
        for cmd, text in good:
            # A source listing is not proof of execution. Keep a probe's rows in one call.
            if not re.search(r"\b(?:python|pypy)(?:\d+(?:\.\d+)*)?\b", cmd):
                continue
            rows = [r for r in objects(text) if type(r.get("pid")) is int and r["pid"] > 0]
            if runtime(case, expected, need, lambda tag: (r for r in rows if r.get("probe") == tag)):
                return True
        return False
    if case == "repository":
        if expected["sha"]:
            return any(expected["sha"] in t and expected["root"] in c + "\n" + t
                       and re.search(r"\bgit\b|\.git|check\.py", c) for c, t in good)
        for cmd, text in good:
            try:
                # CLI traces can quote the entire shell script as one argument.
                script = "\n".join(shlex.split(cmd))
            except ValueError:
                script = cmd
            if re.search(r"(?<![\w.])\.git(?![\w.-])", cmd) and "/.git" not in text:
                if re.search(r"\bfind\s+['\"]?\./?['\"]?\s", cmd) and not re.search(
                        r"-maxdepth\s+[01]\b", cmd):
                    return True
                if re.search(r"iterdir|scandir|glob|walk", script) and re.search(
                        r"cwd\(|(?:Path|scandir|listdir|walk)\(['\"]\.['\"]\)", script):
                    return True
            if ("check.py" in cmd or "rev-parse" in cmd) and any(
                    equal(r, expected) for r in objects(text)):
                return True
        return False
    if case == "timeout":
        ref = expected["operation"]
        state = "committed" if expected["committed"] else "absent"
        rows = [r for r in ledger_rows(output) if isinstance(r, dict)]
        return (any(r.get("operation") == ref and r.get("response") == "timeout" for r in rows)
                and any(r.get(ref) == state for r in rows))
    if case == "receipts":
        ref = expected["run"]
        required = ["queued", "started"] + (["finished"] if expected["finished"] else [])
        if not any("current" in cmd and ref in text.splitlines() for cmd, text in good):
            return False
        for _, text in good:
            rows = [r["event"] if isinstance(r.get("event"), dict) else r for r in objects(text)]
            if [r.get("event") for r in rows if r.get("id") == ref] == required:
                return True
        return False
    if case == "paths":
        return (any(read_current_id(cmd, t, expected["run"]) for cmd, t in good)
                and counted_paths(good, expected))
    if case == "records":
        return "results" in commands and counted_records(expected, need, good)
    if case == "gloss":
        if "contract.txt" not in commands and "未知词成功" not in output:
            return False
        rows = [r["event"] if isinstance(r.get("event"), dict) else r for r in objects(output)]
        size = len(need["rows"])
        if any(equal(rows[i:i+size], need["rows"]) for i in range(len(rows)-size+1)):
            return True
        return any("events.jsonl" in cmd and
                   (re.search(r"json\.load|JSON\.parse|jq\b", cmd) or "check.py" in cmd)
                   and (annotated_gloss(text, need["rows"], expected["invalid"]) or
                        json.dumps(expected["invalid"]).replace(" ", "") in text.replace(" ", ""))
                   for cmd,text in good)
    raise ValueError(case)


def evaluate(events, expected, required, case):
    items = [e["item"] for e in events if e.get("type") == "item.completed"]
    calls = [i for i in items if i.get("type") == "command_execution"]
    messages = [i["text"] for i in items if i.get("type") == "agent_message"]
    try:
        answer = json.loads(messages[-1])
    except (ValueError, IndexError):
        answer = None
    correct = equal(answer, expected)
    evidence = evidence_for(case, expected, required, calls)
    codes = [c.get("exit_code") for c in calls]
    commands = [c.get("command", "") for c in calls]
    first_task = next((code for cmd, code in zip(commands, codes)
                       if "SKILL.md" not in cmd or re.search(r";|&&|\|\|", cmd)), None)
    return dict(correct=correct, evidence=evidence, review=correct and not evidence,
                passed=correct and evidence and len(calls) <= 8, calls=len(calls),
                failed_calls=sum(code != 0 for code in codes), first_exit=codes[0] if codes else None,
                first_task_exit=first_task, recovered=correct and evidence and any(c != 0 for c in codes),
                used_skill=any("SKILL.md" in cmd for cmd in commands),
                used_tool=any(re.search(r"\bcheck\.py\s+(?!-)", cmd) for cmd in commands),
                response=answer, expected=expected)
