#!/usr/bin/env bash
# C-1..C-4: read-only recon of the running install, as the lab user in the VM. No exploit code.
cd ~/my-practice || exit 1
echo "== C-1 docker inspect (user, caps, no-new-privileges, mounts, ports, networks)"
for c in $(docker ps --format '{{.Names}}'); do
  docker inspect "$c" --format '{{.Name}} user={{.Config.User}} privileged={{.HostConfig.Privileged}} capdrop={{.HostConfig.CapDrop}} capadd={{.HostConfig.CapAdd}} secopt={{.HostConfig.SecurityOpt}} readonlyrootfs={{.HostConfig.ReadonlyRootfs}} netmode={{.HostConfig.NetworkMode}} pid={{.HostConfig.PidMode}}'
  docker inspect "$c" --format '{{range .Mounts}}   mount {{.Type}} {{.Source}} -> {{.Destination}} rw={{.RW}}{{"\n"}}{{end}}{{range $p,$b := .NetworkSettings.Ports}}   port {{$p}} -> {{$b}}{{"\n"}}{{end}}'
done
echo "== C-2 from inside the django container (read-only recon)"
docker exec my-practice-django sh -c 'id; echo "-- caps:"; grep Cap /proc/self/status; echo "-- docker socket:"; ls -l /var/run/docker.sock 2>&1 | head -1; echo "-- env names:"; env | cut -d= -f1 | sort | tr "\n" " "; echo; echo "-- writable mounts:"; for d in /app/media /my-practice-data /app/backups /app/staticfiles /app; do [ -w "$d" ] && echo "writable $d" || echo "read-only/absent $d"; done; echo "-- reach:"; python - <<PY
import socket
for host, port in (("postgres",5432),("172.18.0.1",22),("172.18.0.1",9999),("192.168.122.1",22),("1.1.1.1",443),("ghcr.io",443)):
    s=socket.socket(); s.settimeout(2)
    try: s.connect((host,port)); print("  open   ",host,port)
    except Exception as e: print("  closed ",host,port,type(e).__name__)
    finally: s.close()
PY'
echo "== C-3 database role"
docker exec my-practice-db sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -At -c "select rolname, rolsuper, rolcreaterole, rolcreatedb, rolreplication from pg_roles where rolname !~ ^pg_" -c "select datname from pg_database where not datistemplate" -c "select name from pg_available_extensions where installed_version is not null" -c "select count(*) from pg_roles where pg_has_role(current_user, oid, $$member$$) and rolname ~ ^pg_"'
echo "== C-4 secrets at rest"
ls -l .env .gitignore 2>&1; ls -ld ../my-practice-data ../my-practice-data/* 2>&1; ls -l ../my-practice-data/backups | head -5
stat -c '%a %U %n' .env
