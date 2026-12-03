#!/usr/bin/env bash
# Inside the VM, as the lab user: install a released my-practice the way README says a
# self-hoster does (curl prod.py of that tag, then ./prod.py setup), then load demo data.
#   lab-up-release.sh v0.17.0 VM_IP
set -euo pipefail
VERSION="$1"; IP="$2"
mkdir -p ~/my-practice && cd ~/my-practice
curl -fsSO "https://raw.githubusercontent.com/dholbach/my-practice/${VERSION}/prod.py"
chmod +x prod.py
# The access-mode question is answered in .env beforehand: under pexpect, prod.py's plain
# input() sees an empty stdin and takes the default (loopback only), which nothing outside
# the VM could reach. Setup leaves an existing answer alone.
cat > .env <<EOF
MY_PRACTICE_BIND_ADDRESS=0.0.0.0
SECURE_SSL_REDIRECT=false
DJANGO_ALLOWED_HOSTS=${IP},localhost,127.0.0.1
EOF
python3 ~/lab-setup.py "$IP"
./prod.py manage seed_sample_data --yes
