#!/usr/bin/env bash
# Disposable GitHub-hosted runner only. Published upstream v0.7.4.
set -euo pipefail
[[ ${GITHUB_ACTIONS:-} == true && ${RUNNER_ENVIRONMENT:-} == github-hosted ]]
panel=$(python3 -c 'from tools.migration import IMAGE; print(IMAGE)')
legacy=dawsh/marzneshin@sha256:eab940f41d926bcd02f0b639d75a479e8a5acedcc1fc260d071d0c01d9abd9aa
dir=$(mktemp -d)
mkdir "$dir/data" "$dir/panel"
cd "$dir/panel"
echo UVICORN_PORT=18188 > .env
cat > compose.yml <<YAML
services:
  marzneshin:
    image: $legacy
    restart: always
    env_file: .env
    network_mode: host
    environment:
      SQLALCHEMY_DATABASE_URL: sqlite:////var/lib/marzneshin/db.sqlite3
    volumes:
      - $dir/data:/var/lib/marzneshin
YAML
docker compose up -d
curl -fsS --retry 20 --retry-connrefused --retry-delay 2 http://127.0.0.1:18188/dashboard/ >/dev/null
sudo python3 -I "$GITHUB_WORKSPACE/tools/migration.py" <<<yes
grep -Fq "$panel" compose.yml
sudo bash /var/backups/marzneshin/current/rollback.sh
test "$(docker inspect -f '{{.Image}}' "$(docker compose ps -q marzneshin)")" = "$(docker image inspect -f '{{.Id}}' "$legacy")"
