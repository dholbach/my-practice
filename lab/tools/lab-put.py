#!/usr/bin/env python3
"""Copy a local file into the lab VM through the QEMU guest agent, in chunks.

usage: lab-put.py LOCAL_FILE VM_PATH
The command line limit (128 KiB per argument) rules out one-shot copies, so the file goes
over as base64 'input-data' of one guest-exec per 48 KiB chunk, appended to VM_PATH.
VM name and libvirt connection come from LAB_DOMAIN / LAB_CONN (default practice-lab /
qemu:///system), matching lab-exec.py.
"""

import base64
import shlex
import sys
import time
from pathlib import Path

from lab_agent import agent

CHUNK = 48 * 1024


def main():
    src, dst = sys.argv[1], sys.argv[2]
    data = Path(src).read_bytes()
    first = True
    for off in range(0, max(len(data), 1), CHUNK):
        part = data[off : off + CHUNK]
        redirect = ">" if first else ">>"
        pid = agent(
            {
                "execute": "guest-exec",
                "arguments": {
                    "path": "/bin/bash",
                    "arg": ["-c", "cat %s %s" % (redirect, shlex.quote(dst))],
                    "input-data": base64.b64encode(part).decode(),
                    "capture-output": True,
                },
            },
            timeout=60,
        )["pid"]
        while True:
            st = agent({"execute": "guest-exec-status", "arguments": {"pid": pid}}, timeout=60)
            if st["exited"]:
                break
            time.sleep(0.2)
        if st.get("exitcode", 0) != 0:
            error = base64.b64decode(st.get("err-data", "")).decode("utf-8", "replace").strip()
            raise SystemExit("could not write %s: %s" % (dst, error))
        first = False
    print("copied %d bytes to %s" % (len(data), dst))


if __name__ == "__main__":
    main()
