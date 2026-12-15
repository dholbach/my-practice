# Practice lab

A disposable libvirt VM that runs my-practice the way a self-hoster does: `prod.py` and
`docker-compose.prod.yml` of a released tag, images from ghcr.io, no dev tooling. It is for
upgrade rehearsals (v0.17.0 → v0.18.0, #768) and, later, a pen test of the production
configuration (plan first, see the `pentest` skill).

Adapted from `holbach-trier/cloud.holba.ch/lab`. **Demo data only**: never copy a backup of
the real practice in. The privacy rules of the repo apply to the VM too.

## Build

```
lab/build.sh [NAME]      # NAME defaults to practice-lab (qemu:///system)
```

Downloads the Ubuntu 24.04 cloud image once (checked against the published SHA256SUMS),
installs Docker from Docker's apt repo, loads the egress guard and proves it with a packet
counter, then snapshots `base`. The guard blocks the laptop (except DNS/DHCP), the LAN
and all IPv6, and leaves the IPv4 internet open, because the upgrade test pulls from ghcr.io.
A VM or snapshot built earlier keeps its old rules: put the current `tools/nftables-lab.conf`
in its `/etc/nftables.conf` and run `nft -f /etc/nftables.conf`, or rebuild.

## Reach it (never ssh: the guest agent is the channel)

```
python3 lab/tools/lab-exec.py 'command'                  # as root
python3 lab/tools/lab-exec.py --user lab 'command'       # as the lab user
python3 lab/tools/lab-put.py LOCAL_FILE /path/in/the/vm
virsh -c qemu:///system domifaddr practice-lab           # the VM's address
```

`LAB_DOMAIN` picks another VM. The app is at `http://<VM-IP>:8000` from the laptop.

## Upgrade rehearsal

```
IP=$(virsh -c qemu:///system domifaddr practice-lab | awk '/ipv4/ {sub("/.*","",$4); print $4}')
python3 lab/tools/lab-put.py lab/tools/lab-setup.py /home/lab/lab-setup.py
python3 lab/tools/lab-put.py lab/tools/lab-up-release.sh /home/lab/lab-up-release.sh
python3 lab/tools/lab-exec.py --user lab "bash ~/lab-up-release.sh v0.17.0 $IP"
```

That runs the real `./prod.py setup` (a pexpect script answers its prompts), then loads demo
data. Snapshot the result (`virsh snapshot-create-as` with the VM shut off) as
`v0.17.0-seeded`, then follow `docs/operations/RELEASE.md` § PostgreSQL 17 to 18 upgrade with
the v0.18.0 `prod.py` and compose file. `virsh snapshot-revert practice-lab v0.17.0-seeded`
to run it again, or to try a failure on purpose (skip the backup, start without
`--migrate-postgres`).

## Attack runs (later)

`tools/nftables-offline.conf` also blocks every new connection that leaves the VM:
`nft -f /etc/nftables-offline.conf` after the images are pulled, and
`nft delete table inet lab_offline` to lift it.
