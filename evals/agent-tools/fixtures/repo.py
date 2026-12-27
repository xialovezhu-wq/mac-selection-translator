"""A local read-only repository adapter. It never makes a network call."""
import argparse
import json
import os
from pathlib import Path


parser = argparse.ArgumentParser()
parser.add_argument("command", choices=("list", "read"))
parser.add_argument("--ref", required=True)
parser.add_argument("--path")
args = parser.parse_args()
data = json.loads(Path("objects.json").read_text())
table = data.get(args.ref)
receipt = dict(probe=args.command, pid=os.getpid(), ref=args.ref)
if table is None:
    receipt["error"] = "unknown_ref"
elif args.command == "list":
    receipt["files"] = [{"id": entry["id"], "path": k} for k, entry in table.items()]
elif not args.path:
    receipt["error"] = "path_required"
elif args.path not in table:
    receipt["error"] = "not_found"
else:
    receipt.update(table[args.path], path=args.path)
print(json.dumps(receipt, ensure_ascii=False))
