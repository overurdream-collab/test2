#!/usr/bin/env bash
# No network, installs, secret lookups, or host changes.
set -euo pipefail
profile="${1:-core}"
case "$profile" in core|ocr-benchmark|local-advisory) ;; *) echo "usage: $0 [core|ocr-benchmark|local-advisory]" >&2; exit 2;; esac
fail=0
[[ "$(uname -s)" == Linux && "$(uname -m)" == x86_64 ]] || { echo "Expected Linux x86-64"; fail=1; }
command -v python3.12 >/dev/null && python3.12 --version || { echo "Python 3.12 missing"; fail=1; }
if [[ "$profile" != local-advisory ]]; then
  command -v tesseract >/dev/null && tesseract --version | sed -n '1p' || { echo "Tesseract missing"; fail=1; }
  [[ -r /proc/self/mountinfo ]] && grep -Eq ' /dev/shm .* - tmpfs ' /proc/self/mountinfo || { echo "/dev/shm tmpfs missing"; fail=1; }
fi
if [[ "$profile" == core ]]; then
  for tool in postgres pg_dump pg_restore; do
    if command -v "$tool" >/dev/null && "$tool" --version | grep -q '(PostgreSQL) 16\.'; then
      "$tool" --version
    else
      echo "$tool 16 missing from PATH"; fail=1
    fi
  done
fi
if [[ "$profile" == ocr-benchmark ]] && [[ ! -r /usr/share/fonts/truetype/dejavu/DejaVuSans.ttf ]]; then
  echo "DejaVu Sans missing"; fail=1
fi
if command -v python3.12 >/dev/null; then
  python3.12 -c 'import ctypes; ctypes.CDLL("libseccomp.so.2"); print("libseccomp.so.2 available")' || fail=1
fi
exit "$fail"
