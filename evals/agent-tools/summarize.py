"""Summarize the frozen plan, including missing or invalid trials. No CLI is invoked."""
import argparse
from collections import defaultdict
import json
from pathlib import Path
import statistics


def summarize(folder):
    plan = json.loads((folder / "plan.json").read_bytes())
    jobs = {tuple(job) for job in plan["jobs"]}
    if not jobs or len(jobs) != len(plan["jobs"]):
        raise ValueError("Empty or duplicate trial plan")
    groups = defaultdict(list)
    for path in sorted(folder.glob("*.json")):
        if path.name == "plan.json":
            continue
        item = json.loads(path.read_bytes())
        key = item["case"], item["seed"], item["profile"]
        if key not in jobs or item["model_requested"] != plan["model"] or item["cli"] != plan["cli"]:
            raise ValueError("Duplicate or mismatched trial: " + path.name)
        jobs.remove(key)
        groups[item["profile"]].append(item)
    report = {}
    for name in sorted({job[2] for job in plan["jobs"]}):
        rows = groups[name]
        valid = [x for x in rows if x["valid"]]
        report[name] = {
            "planned": sum(job[2] == name for job in plan["jobs"]),
            "completed": len(rows),
            "valid": len(valid),
            "correct": sum(x["correct"] for x in valid),
            "verified": sum(x["passed"] for x in valid),
            "commands": sum(x["calls"] for x in valid),
            "command_errors": sum(x["failed_calls"] for x in valid),
            "seconds_sum": round(sum(x["seconds"] for x in valid), 3),
            "seconds_median": statistics.median(x["seconds"] for x in valid) if valid else None,
            "inspect": [[x["case"], x["seed"]] for x in rows if not x["passed"]],
        }
    return {"missing": sorted(jobs), "profiles": report}


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("folder", type=Path)
    data = summarize(parser.parse_args().folder)
    print(json.dumps(data, indent=2))
    if data["missing"] or any(x["valid"] != x["planned"] for x in data["profiles"].values()):
        raise SystemExit(2)
    if any(x["inspect"] for x in data["profiles"].values()):
        raise SystemExit(1)
