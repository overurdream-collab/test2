#!/usr/bin/env bash
# WSL2 Linux runtime; also exercisable on a disconnected Linux CI host.
set -euo pipefail
umask 077
die() { printf '%s\n' "$*" >&2; exit 1; }
[[ $# -eq 1 ]] || die 'Use: run-pilot.sh FULL_TRUSTED_COMMIT'
commit=$1
[[ "$commit" =~ ^[0-9a-f]{40}$ ]] || die 'Expected the full trusted MCIAS commit.'
(( EUID != 0 )) || die 'Use a dedicated unprivileged Linux user.'
kit=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)
(
    cd "$kit"
    # Loaded code and assets must not have unmanifested files (e.g. .env or local modules).
    [[ -f SHA256SUMS && ! -L SHA256SUMS ]] || die 'Unsafe manifest.'
    if [[ -n $(find . ! -type d ! -type f -print -quit) ]]; then die 'Unexpected special file in bundle.'; fi
    cmp -s <(LC_ALL=C find . -type f ! -path './SHA256SUMS' -printf '%P\n' | LC_ALL=C sort) \
        <(cut -d' ' -f3- SHA256SUMS | LC_ALL=C sort) || die 'Files do not match bundle manifest.'
    sha256sum --check --strict --quiet SHA256SUMS
)
[[ "$(cat "$kit/COMMIT")" == "$commit" ]] || die 'Bundle and expected commit differ.'
[[ "$(uname -m)" == x86_64 ]] || die 'This bundle requires Linux x86-64.'
py=$(command -v python3.12) || die 'Stage CPython 3.12 with venv before isolation.'
pg_bin=${MCIAS_WINDOWS_PG_BIN:-/usr/lib/postgresql/16/bin}
[[ $("$pg_bin/postgres" --version) == *' 16.'* ]] || die 'Stage PostgreSQL 16 before isolation.'
[[ $(tesseract --version 2>/dev/null | sed -n '1p') == "tesseract 5."* ]] || die 'Stage Tesseract 5 and libseccomp2 before isolation.'
"$py" -I -c 'import ctypes,sys; assert sys.version_info[:2]==(3,12); ctypes.CDLL("libseccomp.so.2")'
# A dedicated path, independent of all legacy Docker projects, volumes, and databases.
[[ $HOME == /* && $HOME != /mnt/* ]] || die 'Use a Linux-filesystem home for PostgreSQL and keys.'
state="$HOME/.mcias-wsl-offline-v1/$commit"
mkdir -p -- "$state"
for d in "$HOME/.mcias-wsl-offline-v1" "$state"; do
    [[ ! -L $d && -O $d ]] || die 'Unsafe state directory.'
    chmod 700 -- "$d"
done
exec 9>"$state/run.lock"
flock -n 9 || die 'This isolated pilot instance is already running.'
source_dir="$kit/mcias"
cd "$source_dir"
# Verify a complete local install before using an environment, including after an interruption.
if [[ ! -f "$state/install-complete" ]]; then
    "$py" -I -m venv --clear "$state/venv"
    pip=("$state/venv/bin/python" -I -m pip --isolated --disable-pip-version-check)
    "${pip[@]}" install --no-index --no-deps --only-binary=:all: --require-hashes \
        --find-links "$kit/wheelhouse" -r docs/commercial-readiness/mdia-linux-x86_64-py312.lock
    "${pip[@]}" check
    touch "$state/install-complete"
fi
python="$state/venv/bin/python"
# Keep libpq away from the host's normal database, port, and configuration.
socket_dir=$(mktemp -d /tmp/mcias-win-v1.XXXXXXXX)
db="$state/pgdata"
pg() { local command=$1; shift; env -i PATH="$pg_bin:/usr/bin:/bin" HOME="$HOME" LC_ALL=C "$pg_bin/$command" "$@"; }
started=0
api_pid=
cleanup() {
    if [[ -n $api_pid ]]; then kill "$api_pid" 2>/dev/null || true; wait "$api_pid" 2>/dev/null || true; fi
    if (( started )); then pg pg_ctl -D "$db" -m fast -w stop >/dev/null 2>&1 || printf 'Inspect the isolated PostgreSQL logs before restarting.\n' >&2; fi
    rmdir "$socket_dir" 2>/dev/null || true
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
db_user=$(id -un)
[[ $db_user =~ ^[a-z_][a-z0-9_-]*$ ]] || die 'Use a standard Linux account name.'
if [[ ! -f "$db/PG_VERSION" ]]; then
    [[ ! -e "$db" ]] || die 'Incomplete database initialization: inspect and recover manually.'
    pg initdb -D "$db" -U "$db_user" --auth-local=peer --auth-host=reject --no-locale --encoding=UTF8 >/dev/null
fi
[[ $(cat "$db/PG_VERSION") == 16 ]] || die 'Refusing to open another PostgreSQL major version.'
pg pg_ctl -D "$db" -l "$state/postgres.log" -w \
    -o "-c listen_addresses='' -c unix_socket_directories=$socket_dir -c unix_socket_permissions=0700 -c shared_buffers=64MB -c work_mem=4MB -c max_connections=20" start 9>&- >/dev/null
started=1
[[ $(pg psql -X -h "$socket_dir" -U "$db_user" -d postgres -Atc     "SELECT count(*) FROM pg_available_extensions WHERE name='btree_gist'") == 1 ]]     || die 'Stage the PostgreSQL 16 btree_gist extension from verified system media before isolation.'
db_name=mcias_windows_synthetic_e2e
if [[ $(pg psql -X -h "$socket_dir" -U "$db_user" -d postgres -Atc "SELECT 1 FROM pg_database WHERE datname='$db_name'") != 1 ]]; then
    pg createdb -h "$socket_dir" -U "$db_user" "$db_name"
fi
dsn="postgresql+psycopg://$db_user@/$db_name?host=$socket_dir"
mkdir -p -- "$state/sources"
# Explicit allowlist, no ambient database URL, approvals, proxy or cloud credentials.
common=(env -i "HOME=$HOME" "PATH=$state/venv/bin:/usr/bin:/bin" "LC_ALL=C.UTF-8"
    "PYTHONUTF8=1" "PYTHONDONTWRITEBYTECODE=1" "MCIAS_DATABASE_URL=$dsn"
    "MCIAS_ENVIRONMENT=development" "MCIAS_STORAGE_DIR=$state/sources"
    "MCIAS_PDF_READER=mdia" "MCIAS_MDIA_BUNDLE=$kit/mdia" "MCIAS_RELEASE_COMMIT=$commit")
for name in MFA_ENCRYPTION_KEY STORAGE_KEY; do
    keyfile="$state/$name.hex"
    [[ ! -L "$keyfile" ]] || die 'Refusing to read a symbolic key file.'
    if [[ ! -e "$keyfile" ]]; then "$python" -I -c 'import secrets; print(secrets.token_hex(32))' > "$keyfile"; fi
    value=$(cat "$keyfile")
    [[ $value =~ ^[0-9a-f]{64}$ ]] || die 'Malformed local key; do not regenerate existing keys.'
    common+=("MCIAS_$name=$value")
done
"${common[@]}" MCIAS_E2E_DATABASE_URL="$dsn" "$python" -m mcias.seed --output "$state/synthetic-receipt.json"
printf 'Synthetic receipt (private): %s\n' "$state/synthetic-receipt.json"
printf 'Loopback only: http://127.0.0.1:18740/login (not production-approved)\n'
"${common[@]}" "$python" -m uvicorn mcias.app:app --host 127.0.0.1 --port 18740 --workers 1 --no-access-log &
api_pid=$!
wait "$api_pid"
