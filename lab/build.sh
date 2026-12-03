#!/usr/bin/env bash
# Builds a disposable libvirt VM that runs my-practice the way a self-hoster does, for
# upgrade rehearsals (v0.17.0 -> v0.18.0, #768) and later pen tests. Adapted from
# holbach-trier/cloud.holba.ch/lab/build.sh. Never touches real data: the VM only ever
# gets demo data (seed_sample_data), never a backup of the practice.
#
# Usage: lab/build.sh [NAME]      NAME defaults to $LAB_DOMAIN or "practice-lab".
#
# 1. A libvirt storage pool and the Ubuntu cloud image (checked against the published
#    SHA256SUMS), kept as a shared read-only backing image.
# 2. cloud-init: guest agent, Docker from Docker's own apt repo, pexpect for the
#    interactive prod.py setup. No ssh: the guest agent (tools/lab-exec.py) is the channel.
# 3. The egress guard (tools/nftables-lab.conf), proven with a packet-counter check.
# 4. A snapshot named "base".
set -euo pipefail
export LC_ALL=C  # virsh output is parsed below

NAME="${1:-${LAB_DOMAIN:-practice-lab}}"
CONN="${LAB_CONN:-qemu:///system}"
RELEASE="24.04"
WORK="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
POOL_DIR="/var/lib/libvirt/images/${NAME}"
IMG_CACHE="${XDG_CACHE_HOME:-$HOME/.cache}/my-practice-lab"
SEED_DIR="$(mktemp -d)"
trap 'rm -rf "$SEED_DIR"' EXIT

echo "== $NAME: storage pool =="
if ! virsh -c "$CONN" pool-info "$NAME" >/dev/null 2>&1; then
  virsh -c "$CONN" pool-define-as "$NAME" dir --target "$POOL_DIR"
  virsh -c "$CONN" pool-build "$NAME"
  virsh -c "$CONN" pool-start "$NAME"
fi

echo "== base image (cached) =="
if ! virsh -c "$CONN" vol-info base.qcow2 "$NAME" >/dev/null 2>&1; then
  mkdir -p "$IMG_CACHE"
  IMG="ubuntu-${RELEASE}-server-cloudimg-amd64.img"
  if [ ! -f "$IMG_CACHE/$IMG" ]; then
    curl -fL -C - -o "$IMG_CACHE/$IMG.part" "https://cloud-images.ubuntu.com/releases/${RELEASE}/release/${IMG}"
    curl -fL -o "$IMG_CACHE/SHA256SUMS" "https://cloud-images.ubuntu.com/releases/${RELEASE}/release/SHA256SUMS"
    EXPECTED="$(grep " \*${IMG}\$" "$IMG_CACHE/SHA256SUMS" | awk '{print $1}')"
    [ -n "$EXPECTED" ] || { echo "no checksum found for $IMG in SHA256SUMS" >&2; exit 1; }
    echo "$EXPECTED  $IMG_CACHE/$IMG.part" | sha256sum -c -
    mv "$IMG_CACHE/$IMG.part" "$IMG_CACHE/$IMG"
  fi
  virsh -c "$CONN" vol-create-as "$NAME" base.qcow2 0 --format qcow2
  virsh -c "$CONN" vol-upload base.qcow2 "$IMG_CACHE/$IMG" --pool "$NAME"
fi
virsh -c "$CONN" vol-create-as "$NAME" "${NAME}.qcow2" 40G --format qcow2 \
  --backing-vol base.qcow2 --backing-vol-format qcow2 2>/dev/null \
  || true  # already exists on a re-run

echo "== cloud-init seed =="
cat > "$SEED_DIR/meta-data" <<EOF
instance-id: ${NAME}-$(date +%s)
local-hostname: ${NAME}
EOF
cat > "$SEED_DIR/user-data" <<EOF
#cloud-config
hostname: ${NAME}
manage_etc_hosts: true
users:
  - name: lab
    gecos: practice lab
    groups: [sudo]
    sudo: ALL=(ALL) NOPASSWD:ALL
    shell: /bin/bash
    lock_passwd: true
package_update: true
packages:
  - qemu-guest-agent
  - curl
  - ca-certificates
  - gnupg
  - nftables
  - nmap
  - jq
  - python3
  - python3-pexpect
  - openssl
  - netcat-openbsd
runcmd:
  - [systemctl, enable, --now, qemu-guest-agent]
  - [bash, -c, "install -m 0755 -d /etc/apt/keyrings && curl -fsSL https://download.docker.com/linux/ubuntu/gpg -o /etc/apt/keyrings/docker.asc && chmod a+r /etc/apt/keyrings/docker.asc"]
  - [bash, -c, ". /etc/os-release; echo \"deb [arch=\$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.asc] https://download.docker.com/linux/ubuntu \$VERSION_CODENAME stable\" > /etc/apt/sources.list.d/docker.list"]
  - [apt-get, update]
  - [bash, -c, "DEBIAN_FRONTEND=noninteractive apt-get install -y docker-ce docker-ce-cli containerd.io docker-compose-plugin docker-buildx-plugin"]
  - [usermod, -aG, docker, lab]
  - [touch, /var/lib/lab-ready]
EOF
xorriso -as mkisofs -output "$SEED_DIR/seed.iso" -volid cidata -joliet -rock \
  "$SEED_DIR/user-data" "$SEED_DIR/meta-data" >/dev/null 2>&1
virsh -c "$CONN" vol-create-as "$NAME" seed.iso "$(stat -c%s "$SEED_DIR/seed.iso")"
virsh -c "$CONN" vol-upload seed.iso "$SEED_DIR/seed.iso" --pool "$NAME"

echo "== virt-install =="
virt-install --connect "$CONN" \
  --name "$NAME" --memory 6144 --vcpus 4 \
  --cpu host-passthrough \
  --disk "vol=${NAME}/${NAME}.qcow2,bus=virtio" \
  --disk "vol=${NAME}/seed.iso,device=cdrom" \
  --os-variant ubuntu24.04 \
  --network network=default,model=virtio \
  --channel unix,target_type=virtio,name=org.qemu.guest_agent.0 \
  --graphics none --import --noautoconsole

echo "== waiting for cloud-init (Docker install; a few minutes) =="
export LAB_DOMAIN="$NAME" LAB_CONN="$CONN"
end=$((SECONDS + 900))
until python3 "$WORK/tools/lab-exec.py" --timeout 10 'test -f /var/lib/lab-ready' 2>/dev/null; do
  [ "$SECONDS" -gt "$end" ] && { echo "timed out waiting for /var/lib/lab-ready - check: virsh -c $CONN console $NAME"; exit 1; }
  sleep 10
done
echo "lab-ready"

echo "== installing and proving the egress guard =="
python3 "$WORK/tools/lab-put.py" "$WORK/tools/nftables-lab.conf" /etc/nftables.conf
python3 "$WORK/tools/lab-put.py" "$WORK/tools/nftables-offline.conf" /etc/nftables-offline.conf
python3 "$WORK/tools/lab-exec.py" 'nft -f /etc/nftables.conf && systemctl enable nftables'
python3 "$WORK/tools/lab-exec.py" 'curl -s -o /dev/null -m3 --connect-timeout 2 http://192.168.122.1:22 2>&1; nft list table inet lab | grep -B1 "counter packets"'
echo "   ^ the drop counter for 192.168.122.1 must be above 0, or the guard is not loaded"
python3 "$WORK/tools/lab-exec.py" 'curl -sI -m10 https://ghcr.io | head -1'
echo "   ^ the internet must still answer (the upgrade test pulls images)"

echo "== snapshot: base =="
virsh -c "$CONN" shutdown "$NAME"
end=$((SECONDS + 90))
until [ "$(virsh -c "$CONN" domstate "$NAME")" = "shut off" ]; do
  [ "$SECONDS" -gt "$end" ] && { virsh -c "$CONN" destroy "$NAME" 2>/dev/null || true; break; }
  sleep 2
done
virsh -c "$CONN" snapshot-create-as "$NAME" base "clean Ubuntu ${RELEASE} + Docker, guard proven"
virsh -c "$CONN" start "$NAME"
echo "== done: $NAME is up, snapshot 'base' taken. Next: lab/README.md =="
