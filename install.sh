#!/usr/bin/env bash
# Bootstrap the standard SQLite installation with the same management CLI.
set -euo pipefail
repo=$(curl -fsSL https://api.github.com/repositories/1493312758 |
    python3 -c 'import json,sys; print(json.load(sys.stdin)["full_name"])')
[[ $repo =~ ^[a-zA-Z0-9-]+/marzneshin$ ]] || exit 1
script=$(mktemp)
trap 'rm -f -- "$script"' EXIT
curl -fsSL "https://raw.githubusercontent.com/$repo/master/script.sh" -o "$script"
[[ -s $script ]] && bash -n "$script" || exit 1
prefix=()
if (( EUID )); then prefix=(sudo); fi
"${prefix[@]}" env MARZNESHIN_REPO="$repo" bash "$script" install --fresh </dev/tty
