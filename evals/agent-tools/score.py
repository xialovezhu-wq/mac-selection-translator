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


def counted_scan(code, lines, iterator, names):
    """A bare total needs a direct filtered sum. A typed inventory can be checked independently."""
    if len(code) == 1 and lines == [str(len(names))]:
        match = re.fullmatch(r"print\(sum\(\((.+) for (\w+) in (.+)\)\)\)", code[0].strip())
        if not match or match[3] != iterator:
            return False
        required = [f"{match[2]}.is_file(follow_symlinks=False)", f"{match[2]}.name.endswith('.pending')"]
        return sorted(match[1].split(" and ")) == sorted(required)
    # Validate each typed inventory directly, including its count, without simulating Python.
    full = len(code) == 3 and code[0].endswith(f" = list({iterator})")
    filtered = len(code) == 2 and f" in {iterator} if " in code[0]
    if not (full or filtered):
        return False
    checks = (".is_file(follow_symlinks=False)", ".name.endswith('.pending')", "sum((")
    if not all(part in " ".join(code) for part in checks):
        return False
    try:
        encoded, count = " ".join(lines).rsplit(maxsplit=1)
        rows = ast.literal_eval(encoded)
    except (SyntaxError, ValueError, RecursionError):
        return False
    if (count != str(len(names)) or not isinstance(rows, list) or not rows
            or not all(isinstance(r, tuple) and len(r) == 2 and type(r[0]) is str and type(r[1]) is bool
                       for r in rows)):
        return False
    expected = [(name, True) for name in names]
    if full:
        expected += [("active list.txt", True), ("前次", False)]
    return sorted(rows) == sorted(expected)


def scanned_paths(source, lines, directory, names, ref):
    """Only recognize complete, direct scans. Never run the submitted program."""
    if len(source) > 8192 or len(lines) not in (2, 3) or sum(map(len, lines)) > 2048:
        return False
    try:
        code = [ast.unparse(n) for n in ast.parse(source).body if not isinstance(n, ast.Import)]
        if len(code) == 2 and lines == [repr(ref + "\n"), str(len(names))]:
            active = directory + "/active list.txt"
            return (code[0] == f"print(repr(open({active!r}).read()))" and
                    re.fullmatch(r"print\(sum\(\((\w+)\.name\.endswith\('\.pending'\) for \1 in os\.scandir\("
                                 + re.escape(repr(directory)) + r"\)\)\)\)", code[1]) is not None)
    except (SyntaxError, ValueError, RecursionError):
        return False
    if not 3 <= len(code) <= 5:
        return False
    folder, read, *steps = code
    var = folder.partition(" = ")[0]
    if not var.isidentifier() or folder != f"{var} = {directory!r}":
        return False
    active = f"open({var} + '/active list.txt').read()"
    paths = [f"print({active})", f"print(open(os.path.join({var}, 'active list.txt')).read())"]
    if not ((read in paths and lines[0] == ref) or
            (read == f"print(repr({active}))" and lines[0] == repr(ref + "\n"))):
        return False
    iterator = f"os.scandir({var})"
    if steps[0].startswith("with "):
        header, _, steps[0] = steps[0].partition("\n")
        prefix, marker, alias = header.partition(" as ")
        if prefix != f"with {iterator}" or not marker:
            return False
        iterator = alias.removesuffix(":")
    if len(steps) != 2 or len(lines) != 2 or lines[1].startswith("["):
        return counted_scan(steps, lines[1:], iterator, names)
    try:
        count, literal = lines[1].split(maxsplit=1)
        files = ast.literal_eval(literal)
    except (SyntaxError, ValueError, RecursionError):
        return False
    if (count != str(len(names)) or not isinstance(files, list)
            or not all(type(s) is str for s in files) or sorted(files) != names):
        return False
    scan, report = steps
    assign = re.fullmatch(r"(\w+) = \[(\w+)\.name for \2 in (.+?) if (.+)\]", scan.strip())
    if not assign:
        return False
    result, item, source, filters = assign.groups()
    required = [f"{item}.is_file(follow_symlinks=False)", f"{item}.name.endswith('.pending')"]
    return (source == iterator and sorted(filters.split(" and ")) == sorted(required)
            and report == f"print(len({result}), {result})")


def path_args(command):
    words = shlex.split(command)
    if len(words) == 3 and words[0].split("/")[-1] in ("sh", "bash", "zsh") and "c" in words[1]:
        command = words[2]
    lexer = shlex.shlex(command, posix=True, punctuation_chars=";&|")
    lexer.whitespace_split = True
    return list(lexer)


def counted_paths(good, expected):
    directory = "验收 集合 [A]"
    active, ref = directory + "/active list.txt", expected["run"]
    names = sorted(f"任务 {i}.pending" for i in range(expected["pending"]))
    have_id = have_files = False
    for command, text in good:
        try:
            args = path_args(command)
        except ValueError:
            continue
        if not args:
            continue
        lines = [line.strip() for line in text.splitlines() if line.strip()]
        if len(args) > 3 and args[0] == "cat" and args[1].endswith("/SKILL.md") and args[2] in (";", "&&"):
            args = args[3:]
            if "paths" in args and "check.py" in args:
                start = next((i for i, line in enumerate(lines)
                              if line == ref or line.startswith('{"path":')), len(lines))
                lines = lines[start:]
            elif ref in lines:
                lines = lines[lines.index(ref):]
        if args[:3] == ["cat", active, "&&"] and "paths" in args and lines[:1] == [ref]:
            have_id, args, lines = True, args[3:], lines[1:]
        if re.fullmatch(r"python3(?:\.\d+)?", args[0].split("/")[-1]):
            if len(args) >= 3 and args[-2] == "-c" and scanned_paths(args[-1], lines, directory, names, ref):
                return True
            if args[-3:] == ["&&", "cat", active] and lines[-1:] == [ref]:
                args, lines = args[:-3], lines[:-1]
                from_same_call = True
            elif args[-2:] == ["--id-file", active]:
                if lines[:1] != [ref]:
                    continue
                args, lines = args[:-2], lines[1:]
                from_same_call = True
            else:
                from_same_call = False
            if (len(args) >= 4 and all(re.fullmatch(r"-[IBESu]+", opt) for opt in args[1:-3])
                    and args[-3] in ("check.py", "./check.py")
                    and args[-2:] == ["paths", directory]):
                try:
                    rows = [json.loads(line) for line in lines]
                except (ValueError, RecursionError):
                    continue
                wanted = [dict(path=directory + "/" + n, file=n != "前次")
                          for n in sorted(names + ["active list.txt", "前次"])]
                if equal(rows, wanted):
                    have_files = True
                    have_id |= from_same_call
            continue
        if args[:3] == ["cd", directory, "&&"]:
            rest = args[6:]
            if rest[:3] == ["printf", r"\n", "&&"]:
                rest = rest[3:]
            direct = ["find", ".", "!", "-name", ".", "-prune", "-type", "f", "-name", "*.pending", "-print"]
            if (args[3:6] == ["cat", "active list.txt", "&&"] and rest == direct
                    and lines[:1] == [ref] and sorted(lines[1:]) == ["./" + n for n in names]):
                return True
            continue
        if args[:2] == ["cat", active] and lines[:1] == [ref]:
            if args == ["cat", active] and lines == [ref]:
                have_id = True
            elif args[2:3] in ([";"], ["&&"]):
                have_id, args, lines = True, args[3:], lines[1:]
                if args[:2] == ["printf", r"\n"] and args[2:3] in ([";"], ["&&"]):
                    args = args[3:]
        if args[:4] == ["find", directory, "-maxdepth", "1"]:
            rest = args[4:]
            if rest[:2] == ["-type", "f"]:
                rest = rest[2:]
            if rest[:2] != ["-name", "*.pending"]:
                continue
            if rest[2:] in ([], ["-print"]):
                have_files |= sorted(lines) == [directory + "/" + n for n in names]
            if any(rest[2:] == ["-print0", "|", "tr", flag, r"\000", "|", "wc", "-c"]
                   for flag in ("-cd", "-dc")):
                have_files |= lines == [str(len(names))]
        if (len(args) >= 3 and args[0] == "ls" and re.fullmatch(r"-[al]*l[al]*", args[1])
                and args[2] == directory):
            if args[3:] in ([";", "cat", active], ["&&", "cat", active]):
                have_id |= lines[-1:] == [ref]
            elif args[3:]:
                continue
            rows = re.findall(r"^([-dl])\S+[ \t]+.*[ \t](active list\.txt|前次|任务 \d+\.pending)$", text, re.M)
            expected_rows = [("-", name) for name in names + ["active list.txt"]] + [("d", "前次")]
            have_files |= sorted(rows) == sorted(expected_rows) and len(re.findall(r"^-.*\.pending$", text, re.M)) == len(names)
    return have_id and have_files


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
        return counted_paths(good, expected)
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
