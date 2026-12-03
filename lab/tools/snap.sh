#!/usr/bin/env bash
# lab/tools/snap.sh NAME [DESCRIPTION]: shut the lab VM down cleanly, snapshot it, start it
# again. Internal qcow2 snapshots need the VM off; revert with
#   virsh -c qemu:///system snapshot-revert practice-lab NAME && virsh -c qemu:///system start practice-lab
set -euo pipefail
DOM="${LAB_DOMAIN:-practice-lab}"; CONN="${LAB_CONN:-qemu:///system}"; NAME="$1"
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
python3 "$HERE/lab-exec.py" sync || true
virsh -c "$CONN" shutdown "$DOM" >/dev/null
for _ in $(seq 40); do [ "$(LC_ALL=C virsh -c "$CONN" domstate "$DOM")" = "shut off" ] && break; sleep 3; done
virsh -c "$CONN" snapshot-create-as "$DOM" "$NAME" "${2:-}" >/dev/null
virsh -c "$CONN" start "$DOM" >/dev/null
for _ in $(seq 40); do python3 "$HERE/lab-exec.py" --timeout 5 true 2>/dev/null && break; sleep 3; done
echo "snapshot $NAME taken"
