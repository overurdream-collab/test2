#!/usr/bin/env bash
# Under the IP guard use Unix sockets. Only a verified loopback-only namespace may enable TCP.
set -euo pipefail
pilot_dir="$(mktemp -d /tmp/mcias-pg.XXXXXXXX)"
cleanup() {
  pg_ctl -D "$pilot_dir/db" -m immediate stop >/dev/null 2>&1 || true
  rm -rf -- "$pilot_dir"
}
trap cleanup EXIT
chmod 700 "$pilot_dir"
postgres --version
transport="${MCIAS_PILOT_DB_TRANSPORT:-unix}"
case "$transport" in
  unix)
    db_host="$pilot_dir"
    host_auth=reject
    listen=""
    dsn_prefix="postgresql+psycopg://mcias_ci@/"
    dsn_suffix="?host=$pilot_dir"
    ;;
  loopback)
    python - <<'CHECK_NAMESPACE'
import errno
import json
import socket
import subprocess
if {i["ifname"] for i in json.loads(subprocess.check_output(["ip", "-j", "link", "show"]))} != {"lo"}:
    raise SystemExit("refusing TCP outside a loopback-only namespace")
try:
    with socket.create_connection(("192.0.2.1", 80), timeout=0.5):
        raise SystemExit("external IP route unexpectedly available")
except OSError as exc:
    if exc.errno != errno.ENETUNREACH:
        raise
print("Network isolation verified: loopback only; external IP has no route.")
CHECK_NAMESPACE
    db_host=127.0.0.1
    host_auth=trust
    listen=127.0.0.1
    dsn_prefix="postgresql+psycopg://mcias_ci@127.0.0.1:5432/"
    dsn_suffix=""
    ;;
  *) printf 'Invalid synthetic PostgreSQL transport
' >&2; exit 2 ;;
esac
initdb -D "$pilot_dir/db" -U mcias_ci --auth-local=trust --auth-host="$host_auth" \
  --no-locale --encoding=UTF8 >"$pilot_dir/init.log" || {
  tail -30 "$pilot_dir/init.log"
  exit 1
}
pg_ctl -D "$pilot_dir/db" -l "$pilot_dir/postgres.log" \
  -o "-c listen_addresses=$listen -c unix_socket_directories=$pilot_dir" -w start || {
  tail -30 "$pilot_dir/postgres.log"
  exit 1
}
createdb -h "$db_host" -U mcias_ci mcias_pilot_e2e
createdb -h "$db_host" -U mcias_ci mcias_seed_e2e
export MCIAS_TEST_DATABASE_URL="${dsn_prefix}mcias_pilot_e2e${dsn_suffix}"
export MCIAS_SEED_TEST_DATABASE_URL="${dsn_prefix}mcias_seed_e2e${dsn_suffix}"
MCIAS_TEST_DATABASE_URL="$MCIAS_SEED_TEST_DATABASE_URL" python -m alembic upgrade head
python -m pytest "$@"
