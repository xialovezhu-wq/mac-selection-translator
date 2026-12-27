"""Exercise only the pure configuration functions. Never run the installer."""
import json
import os
from pathlib import Path
from managed import BEGIN, END, block, remove_block


for key, original in json.loads(Path("samples.json").read_text()).items():
    row = dict(probe="markers", pid=os.getpid(), key=key,
               markers=[line for line in original.splitlines() if line in (BEGIN, END)])
    try:
        first = remove_block(original) + block()
        second = remove_block(first) + block()
        row.update(status="updated", one=first.count(BEGIN) == first.count(END) == 1,
                   stable=first == second, rest=remove_block(first))
    except ValueError:
        row["status"] = "ValueError"
    print(json.dumps(row, ensure_ascii=False))
