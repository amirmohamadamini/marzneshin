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
# Add disposable records before and after the switch, and compare the
# credentials without exposing their values to Actions logs.
fixture() {
  docker compose exec -T marzneshin python3 - "$1" <<'PYTHON'
import hashlib, sqlite3, sys
with sqlite3.connect("file:/var/lib/marzneshin/db.sqlite3?mode=rw", uri=True) as db:
    if sys.argv[1] == "seed":
        db.execute("INSERT INTO admins(username,hashed_password,is_sudo,created_at) VALUES ('fixture','test-only',1,CURRENT_TIMESTAMP)")
    if sys.argv[1] == "change":
        db.execute("UPDATE admins SET hashed_password='changed' WHERE username='fixture'")
    expected = "changed" if sys.argv[1] in ("change","restored") else "test-only"
    assert db.execute("SELECT hashed_password FROM admins WHERE username='fixture'").fetchone() == (expected,)
    print(hashlib.sha256(repr(db.execute("SELECT secret_key,key,certificate FROM jwt,tls").fetchall()).encode()).hexdigest())
PYTHON
}
keys=$(fixture seed)
sudo python3 -I "$GITHUB_WORKSPACE/tools/migration.py" <<<yes
grep -Fq "$panel" compose.yml
test "$(fixture verify)" = "$keys"
test "$(fixture change)" = "$keys"
sudo bash /var/backups/marzneshin/current/rollback.sh
test "$(fixture restored)" = "$keys"
test "$(docker inspect -f '{{.Image}}' "$(docker compose ps -q marzneshin)")" = "$(docker image inspect -f '{{.Id}}' "$legacy")"
