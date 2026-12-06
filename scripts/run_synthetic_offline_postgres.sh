#!/usr/bin/env bash
# Run with scripts/check_offline_pilot.py. Use only an empty, disposable local database.
set -euo pipefail
pilot_dir="$(mktemp -d /tmp/mcias-pg.XXXXXXXX)"
cleanup() {
  pg_ctl -D "$pilot_dir/db" -m immediate stop >/dev/null 2>&1 || true
  rm -rf -- "$pilot_dir"
}
trap cleanup EXIT
chmod 700 "$pilot_dir"
postgres --version
initdb -D "$pilot_dir/db" -U mcias_ci --auth-local=trust --auth-host=reject \
  --no-locale --encoding=UTF8 >"$pilot_dir/init.log" || {
  tail -30 "$pilot_dir/init.log"
  exit 1
}
pg_ctl -D "$pilot_dir/db" -l "$pilot_dir/postgres.log" \
  -o "-c listen_addresses= -c unix_socket_directories=$pilot_dir" -w start || {
  tail -30 "$pilot_dir/postgres.log"
  exit 1
}
createdb -h "$pilot_dir" -U mcias_ci mcias_pilot_e2e
export MCIAS_TEST_DATABASE_URL="postgresql+psycopg://mcias_ci@/mcias_pilot_e2e?host=$pilot_dir"
python -m pytest "$@"
