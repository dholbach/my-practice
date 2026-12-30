#!/usr/bin/env python3
"""Run a command inside the lab VM through the QEMU guest agent (no network, no ssh).

usage: lab-exec.py [--timeout S] [--user lab|root] -- 'shell command'
Runs as root by default (the agent's own user); --user lab runs it in a login shell of that user.
Prints the command's stdout then stderr, and exits with its exit code.
VM name and libvirt connection come from LAB_DOMAIN / LAB_CONN (default practice-lab /
qemu:///system) so this script works unmodified against any lab built with build.sh.
"""

import argparse
import base64
import shlex
import sys
import time

from lab_agent import agent


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--timeout", type=int, default=120)
    ap.add_argument("--user", default="root")
    ap.add_argument("cmd", nargs=1)
    a = ap.parse_args()
    cmd = a.cmd[0]
    if a.user != "root":
        # Quoted for the root shell the agent starts, which would expand $VAR itself.
        cmd = "runuser -l %s -c %s" % (shlex.quote(a.user), shlex.quote(cmd))
    pid = agent(
        {
            "execute": "guest-exec",
            "arguments": {"path": "/bin/bash", "arg": ["-c", cmd], "capture-output": True},
        }
    )["pid"]
    end = time.time() + a.timeout
    while True:
        st = agent({"execute": "guest-exec-status", "arguments": {"pid": pid}})
        if st["exited"]:
            break
        if time.time() > end:
            raise SystemExit("timeout after %ds (command still running in the VM)" % a.timeout)
        time.sleep(1)
    for key, stream in (("out-data", sys.stdout), ("err-data", sys.stderr)):
        if st.get(key):
            stream.write(base64.b64decode(st[key]).decode("utf-8", "replace"))
    sys.exit(st.get("exitcode", 0))


if __name__ == "__main__":
    main()
