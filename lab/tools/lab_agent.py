"""Talk to the lab VM's QEMU guest agent through virsh (no network, no ssh).

Shared by lab-exec.py and lab-put.py. The VM name and libvirt connection come
from LAB_DOMAIN / LAB_CONN (default practice-lab / qemu:///system), so the tools
work unmodified against any lab built with build.sh.
"""

import json
import os
import subprocess

DOM = os.environ.get("LAB_DOMAIN", "practice-lab")
CONN = os.environ.get("LAB_CONN", "qemu:///system")


def agent(payload, timeout=30):
    """Send one guest-agent command and return its ``return`` value."""
    out = subprocess.run(
        ["virsh", "-c", CONN, "qemu-agent-command", DOM, json.dumps(payload)],
        capture_output=True,
        text=True,
        timeout=timeout,
    )
    if out.returncode:
        raise SystemExit("virsh: " + out.stderr.strip())
    return json.loads(out.stdout)["return"]
