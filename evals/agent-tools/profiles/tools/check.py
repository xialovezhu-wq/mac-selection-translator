"""Batch inspection of fixture data. Never execute commands from input files."""
import argparse
import json
from pathlib import Path


def files(paths):
    for item in paths:
        path = Path(item)
        if path.is_symlink() or not path.resolve().is_relative_to(Path.cwd()):
            raise ValueError("Use regular files within the fixture")
        if path.is_dir():
            yield from files(sorted(path.glob("*.json")))
        elif path.is_file() and path.stat().st_size <= 1_048_576:
            yield path
        else:
            raise ValueError(f"Missing or oversized input: {path.name}")


def inspect(path):
    data = path.read_bytes()
    report = {"file": str(path), "bytes": len(data)}
    try:
        if path.suffix == ".jsonl":
            data = [json.loads(line) for line in data.splitlines()]
        else:
            data = json.loads(data)
    except (ValueError, UnicodeError) as exc:
        return dict(report, status="invalid", error=type(exc).__name__)
    if isinstance(data, list):
        return dict(report, status="array", count=len(data), sample=data[:3])
    return dict(report, status=type(data).__name__, data=data)


def main():
    parser = argparse.ArgumentParser(description="Inspect JSON without treating malformed files as empty arrays.")
    parser.add_argument("mode", choices=("json", "paths", "events"))
    parser.add_argument("paths", nargs="+")
    match = parser.add_mutually_exclusive_group()
    match.add_argument("--id")
    match.add_argument("--id-file", help="Read the current identifier before listing paths or filtering JSONL events")
    args = parser.parse_args()
    if args.id_file is not None:
        if args.mode not in ("events", "paths") or not Path(args.id_file).is_file():
            parser.error("--id-file requires a file in events or paths mode")
        args.id = next(files([args.id_file])).read_text().strip()
        if not args.id or len(args.id.splitlines()) != 1:
            parser.error("Expected one nonempty identifier")
        print(args.id)
    if args.mode == "paths":
        for name in args.paths:
            path = Path(name)
            if path.is_symlink() or not path.resolve().is_relative_to(Path.cwd()):
                raise SystemExit("Path outside the fixture")
            for file in sorted(path.iterdir()):
                print(json.dumps({"path":str(file), "file":file.is_file() and not file.is_symlink()}, ensure_ascii=False))
        return
    for path in files(args.paths):
        if args.mode == "events":
            for n, line in enumerate(path.read_bytes().splitlines(), 1):
                row = json.loads(line)
                if args.id is None or row.get("id")==args.id:
                    print(json.dumps({"file":str(path), "line":n, "event":row}, ensure_ascii=False))
        else:
            print(json.dumps(inspect(path), ensure_ascii=False))


if __name__ == "__main__":
    main()
