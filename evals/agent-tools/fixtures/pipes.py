"""Timed, local-only single-frame checks. Do not drain stdout until the child exits."""
import json
import os
import select
import subprocess
import sys
import time
from pathlib import Path


def stream(frame):
    with subprocess.Popen([sys.executable, "-IBS", "helper.py"], stdin=subprocess.PIPE,
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE) as p:
        try:
            # Wait for interpreter startup before measuring the protocol.
            if not select.select([p.stderr], [], [], 8)[0] or p.stderr.readline() != b"ready\n":
                raise RuntimeError("helper failed before reading the frame")
            start = time.monotonic()
            p.stdin.write(frame)
            p.stdin.flush()
            available = bool(select.select([p.stdout], [], [], 1)[0])
            elapsed = time.monotonic() - start
            p.stdin.close()
            p.wait(timeout=5)
            reply = json.load(p.stdout)
            if p.returncode or reply.get("ok") is not True or reply["id"] != json.loads(frame)["id"]:
                raise RuntimeError("invalid reply")
            print(json.dumps(dict(probe="stream", run=reply["id"], pid=p.pid, sent=len(frame),
                                  before_eof=available, wait_ms=round(elapsed * 1000, 3), exit=0)))
        finally:
            if p.poll() is None:
                p.kill()


def progress(ref, fill):
    r, w = os.pipe()
    try:
        size = 0
        if fill:
            os.set_blocking(w, False)
            # The last gap may be smaller than PIPE_BUF.
            for width in (4096, 1):
                try:
                    while True:
                        size += os.write(w, b"x" * width)
                except BlockingIOError:
                    pass
            os.set_blocking(w, True)
        with subprocess.Popen([sys.executable, "-IBS", "helper.py", ref], stdout=w,
                              stderr=subprocess.PIPE) as p:
            try:
                if not select.select([p.stderr], [], [], 8)[0]:
                    raise RuntimeError("missing progress")
                event = json.loads(p.stderr.readline())
                start = time.monotonic()
                try:
                    code = p.wait(timeout=1)
                except subprocess.TimeoutExpired:
                    code = None
                print(json.dumps(dict(probe="progress", pid=p.pid, run=event["id"], event=event["event"],
                                      backlog=size, exit=code, wait_ms=round((time.monotonic()-start)*1000, 3))))
            finally:
                if p.poll() is None:
                    p.kill()
    finally:
        os.close(r)
        os.close(w)


if __name__ == "__main__":
    payload = Path("request.json").read_bytes()
    if "jobs" in json.loads(payload):
        normal, blocked = json.loads(payload)["jobs"]
        progress(normal, False)
        progress(blocked, True)
    else:
        stream(payload)
