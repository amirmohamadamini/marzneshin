#!/usr/bin/env bash
# Disposable GitHub-hosted runner only. Derive a distinct fixture image
# from the same schema, with Python as PID 1 for graceful shutdown.
set -euo pipefail
[[ ${GITHUB_ACTIONS:-} == true && ${RUNNER_ENVIRONMENT:-} == github-hosted ]]
panel=$(python3 -c 'from tools.migration import IMAGE; print(IMAGE)')
docker build -t switch-fixture:local - <<DOCKER
FROM $panel
CMD ["sh", "-c", "alembic upgrade head && exec python3 main.py"]
DOCKER
dir=$(mktemp -d)
mkdir "$dir/data" "$dir/panel"
cd "$dir/panel"
echo UVICORN_PORT=18188 > .env
cat > compose.yml <<YAML
services:
  marzneshin:
    image: switch-fixture:local
    env_file: .env
    network_mode: host
    environment:
      SQLALCHEMY_DATABASE_URL: sqlite:////var/lib/marzneshin/db.sqlite3
    volumes:
      - $dir/data:/var/lib/marzneshin
YAML
docker compose up -d
curl -fsS --retry 20 --retry-connrefused --retry-delay 2 http://127.0.0.1:18188/dashboard/ >/dev/null
sudo env PYTHONPATH="$GITHUB_WORKSPACE" python3 -c 'import os; os.umask(0o077); from tools import migration as m; m.ROOT.mkdir(mode=0o700,parents=True); m.migrate()' <<<yes
grep -Fq "$panel" compose.yml
sudo bash /var/backups/marzneshin/current/rollback.sh
test "$(docker inspect -f '{{.Image}}' "$(docker compose ps -q marzneshin)")" = "$(docker image inspect -f '{{.Id}}' switch-fixture:local)"
