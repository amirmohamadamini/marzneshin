#!/usr/bin/env bash
set -euo pipefail
umask 077
dir=$(mktemp -d)
trap 'rm -rf -- "$dir"' EXIT
curl -fsSL https://api.github.com/repositories/1493312758/tarball/master |
  tar -xz -C "$dir" --no-wildcards-match-slash --wildcards '*/tools/migration*.py' '*/script.sh'
prefix=()
if (( EUID )); then prefix=(sudo); fi
"${prefix[@]}" python3 -I "$dir"/*/tools/migration.py </dev/tty
