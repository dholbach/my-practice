#!/usr/bin/env python3
"""Copy a local file into the lab VM through the QEMU guest agent, in chunks.

usage: lab-put.py LOCAL_FILE VM_PATH
The command line limit (128 KiB per argument) rules out one-shot copies, so the file goes
over as base64 'input-data' of one guest-exec per 48 KiB chunk, appended to VM_PATH.
VM name and libvirt connection come from LAB_DOMAIN / LAB_CONN (default practice-lab /
qemu:///system), matching lab-exec.py.
"""

import base64
import json
import os
import subprocess
import sys
import time
from pathlib import Path

DOM = os.environ.get("LAB_DOMAIN", "practice-lab")
CONN = os.environ.get("LAB_CONN", "qemu:///system")
CHUNK = 48 * 1024


def agent(payload):
    out = subprocess.run(
        ["virsh", "-c", CONN, "qemu-agent-command", DOM, json.dumps(payload)],
        capture_output=True,
        text=True,
        timeout=60,
    )
    if out.returncode:
        raise SystemExit("virsh: " + out.stderr.strip())
    return json.loads(out.stdout)["return"]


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
                    "arg": ["-c", "cat %s %s" % (redirect, dst)],
                    "input-data": base64.b64encode(part).decode(),
                    "capture-output": True,
                },
            }
        )["pid"]
        while not agent({"execute": "guest-exec-status", "arguments": {"pid": pid}})["exited"]:
            time.sleep(0.2)
        first = False
    print("copied %d bytes to %s" % (len(data), dst))


if __name__ == "__main__":
    main()
