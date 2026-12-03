#!/usr/bin/env bash
# Inside the VM, as the lab user: switch the running install from "other devices on the
# network, plain HTTP" to "HTTPS reverse proxy on this machine" (SECURITY.md, Network
# Exposure): Caddy with its internal CA in front, port 8000 on loopback only.
set -euo pipefail
cd ~/my-practice
DOMAIN="${1:-practice.lab.test}"
sudo DEBIAN_FRONTEND=noninteractive apt-get install -y caddy >/dev/null
sed -i '/^MY_PRACTICE_BIND_ADDRESS=/d;/^SECURE_SSL_REDIRECT=/d;/^DJANGO_ALLOWED_HOSTS=/d' .env
cat >> .env <<EOF
MY_PRACTICE_BIND_ADDRESS=127.0.0.1
SECURE_SSL_REDIRECT=true
DJANGO_ALLOWED_HOSTS=${DOMAIN},localhost,127.0.0.1
EOF
printf '%s {\n\ttls internal\n\treverse_proxy 127.0.0.1:8000\n}\n' "$DOMAIN" | sudo tee /etc/caddy/Caddyfile >/dev/null
sudo systemctl restart caddy
./prod.py start >/dev/null 2>&1
for _ in $(seq 40); do [ "$(docker inspect -f '{{.State.Health.Status}}' my-practice-django)" = healthy ] && break; sleep 3; done
sleep 3
curl -sk --resolve "${DOMAIN}:443:127.0.0.1" -o /dev/null -w "proxy -> app: %{http_code}\n" "https://${DOMAIN}/accounts/login/"
