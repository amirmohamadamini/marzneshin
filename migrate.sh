#!/usr/bin/env bash
# Download the migration tool and switch an upstream Marzneshin panel to this fork.
set -euo pipefail
umask 077
guide=https://github.com/amirmohamadamini/marzneshin/blob/master/docs/migration.md
fail() {
  printf 'Error: %s\n' "$1" >&2
  printf 'Guide: %s\n' "$guide" >&2
  exit 1
}

echo "Marzneshin fork migration"
for tool in curl tar python3; do
  command -v "$tool" >/dev/null || fail "'$tool' is not installed. Install it (for example: sudo apt install $tool) and run this command again."
done
python3 -c 'import sqlite3, sys; sys.exit(sys.version_info < (3, 8))' 2>/dev/null ||
  fail "Python 3.8 or newer with the sqlite3 module is required."
prefix=()
if ((EUID)); then
  command -v sudo >/dev/null || fail "Run this command as root, or install sudo."
  prefix=(sudo)
fi
# The tool asks questions, so it needs a terminal even when piped from curl.
{ : </dev/tty; } 2>/dev/null || fail "Run this command in an interactive terminal (for example over SSH)."

dir=$(mktemp -d)
trap 'rm -rf -- "$dir"' EXIT
echo "Downloading the migration tool…"
curl -fsSL --retry 3 https://api.github.com/repositories/1493312758/tarball/master |
  tar -xz -C "$dir" --no-wildcards-match-slash --wildcards '*/tools/migration*.py' '*/script.sh' ||
  fail "Could not download the migration tool from GitHub. Check this server's internet access and try again."
${prefix[@]+"${prefix[@]}"} python3 -I "$dir"/*/tools/migration.py </dev/tty
