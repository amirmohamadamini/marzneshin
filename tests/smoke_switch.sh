#!/usr/bin/env bash
# Disposable GitHub-hosted runner only. Published upstream v0.7.4.
set -euo pipefail
[[ ${GITHUB_ACTIONS:-} == true && ${RUNNER_ENVIRONMENT:-} == github-hosted ]]
panel=$(python3 -c 'from tools.migration import IMAGE; print(IMAGE)')
legacy=dawsh/marzneshin@sha256:eab940f41d926bcd02f0b639d75a479e8a5acedcc1fc260d071d0c01d9abd9aa
dir=$(mktemp -d)
backend=${1:-sqlite}
data="$dir/data"
config="$dir/panel"
if [[ $backend == sqlite ]]; then
  config=/etc/opt/marzneshin
  data=/var/lib/marzneshin
  [[ ! -e $config && ! -e $data && ! -e /usr/local/bin/marzneshin ]]
  sudo mkdir -p "$config" "$data"
  sudo chown "$USER" "$config" "$data"
  curl -fsSL https://raw.githubusercontent.com/marzneshin/marzneshin/v0.7.4/script.sh -o "$dir/original"
  echo "76ee1771184397120eacb437212226359a78a78cc6105061dbf3792fcfeb8199  $dir/original" | sha256sum -c
  sudo install "$dir/original" /usr/local/bin/marzneshin
else
  mkdir "$config" "$data"
fi
cd "$config"
echo UVICORN_PORT=18188 > .env
password=$(openssl rand -hex 18)
case "$backend" in
  sqlite) url=sqlite:////var/lib/marzneshin/db.sqlite3 ;;
  mysql|mariadb)
    image=mysql:8.4
    if [[ $backend == mariadb ]]; then image=mariadb:11; fi
    url="$backend+pymysql://root:${password}@127.0.0.1/marzneshin"
    port=3306
    settings="${backend^^}_ROOT_PASSWORD: $password
      ${backend^^}_DATABASE: marzneshin"
    if [[ $backend == mysql ]]; then
      # MariaDB covers the old installer: root and a literal password. This
      # one covers the current installer: its own user and values from .env.
      printf 'DB_PASSWORD=%s\nDB_ROOT_PASSWORD=%s\n' "$password" "$(openssl rand -hex 18)" >> .env
      url='mysql+pymysql://marzneshin:${DB_PASSWORD}@127.0.0.1/marzneshin'
      settings='MYSQL_ROOT_PASSWORD: "${DB_ROOT_PASSWORD}"
      MYSQL_DATABASE: marzneshin
      MYSQL_USER: marzneshin
      MYSQL_PASSWORD: "${DB_PASSWORD}"'
    fi
    ;;
  postgres)
    image=postgres:16
    url="postgresql+psycopg://postgres:${password}@127.0.0.1/marzneshin"
    port=5432
    settings="POSTGRES_USER: postgres
      POSTGRES_PASSWORD: $password
      POSTGRES_DB: marzneshin"
    ;;
  *) exit 2 ;;
esac
cat > docker-compose.yml <<YAML
services:
  marzneshin:
    image: $legacy
    restart: always
    env_file: .env
    network_mode: host
    environment:
      SQLALCHEMY_DATABASE_URL: "$url"
    volumes:
      - $data:/var/lib/marzneshin
YAML
if [[ $backend != sqlite ]]; then
  cat >> docker-compose.yml <<YAML
    depends_on: [db]
  db:
    image: $image
    environment:
      $settings
    ports:
      - "127.0.0.1:$port:$port"
YAML
  if [[ $backend != postgres ]]; then
    # Match the upstream nested server mount. Never copy a running data directory.
    printf '    volumes:\n      - %s/data/mysql:/var/lib/mysql\n' "$dir" >> docker-compose.yml
  fi
  docker compose up -d db
  db_id=$(docker compose ps -q db)
  # Initialization servers may accept local sockets before TCP is ready.
  probe=(docker compose exec -T db)
  case "$backend" in
    postgres) probe+=(pg_isready -h 127.0.0.1 -U postgres -d marzneshin) ;;
    mysql) probe+=(mysqladmin -h 127.0.0.1 ping) ;;
    mariadb) probe+=(healthcheck.sh --connect --innodb_initialized) ;;
  esac
  for _ in {1..60}; do
    if "${probe[@]}" >/dev/null 2>&1; then break; fi
    sleep 2
  done
  "${probe[@]}" >/dev/null
fi
docker compose up -d marzneshin
curl -fsS --retry 20 --retry-connrefused --retry-delay 2 http://127.0.0.1:18188/dashboard/ >/dev/null
# Add disposable records before and after the switch, and compare the
# credentials without exposing their values to Actions logs.
fixture() {
  docker compose exec -T marzneshin python3 - "$1" <<'PYTHON'
import hashlib, os, sys
from sqlalchemy import create_engine
with create_engine(os.environ["SQLALCHEMY_DATABASE_URL"]).begin() as conn:
    query = conn.exec_driver_sql
    revision = "57eba0a293f2" if sys.argv[1] in ("seed", "restored", "verify-old") else "61b7ca2de5f4"
    assert query("SELECT version_num FROM alembic_version").scalar_one() == revision
    if sys.argv[1] == "seed":
        query("INSERT INTO admins(username,hashed_password,is_sudo,created_at) VALUES ('fixture','test-only',TRUE,CURRENT_TIMESTAMP)")
    if sys.argv[1] == "change":
        query("UPDATE admins SET hashed_password='changed' WHERE username='fixture'")
    expected = "changed" if sys.argv[1] in ("change","restored") else "test-only"
    assert query("SELECT hashed_password FROM admins WHERE username='fixture'").fetchone() == (expected,)
    jwt = query("SELECT secret_key FROM jwt").scalar_one()
    tls = tuple(query("SELECT * FROM tls").one())
    assert jwt and all(tls)
    print(hashlib.sha256(repr((jwt, tls)).encode()).hexdigest())
PYTHON
}
keys=$(fixture seed)
if [[ $backend == sqlite ]]; then
  # Fail only the candidate startup, after the real upgrade. The recovery
  # code must downgrade and restart upstream before another switch.
  cat > "$dir/docker" <<'STUB'
#!/usr/bin/env bash
if [[ "$*" == *" up -d --force-recreate "* ]] && grep -q 'amiramini/marzneshin@' docker-compose.yml; then
  touch ./injected
  exit 1
fi
exec /usr/bin/docker "$@"
STUB
  chmod +x "$dir/docker"
  if sudo env PATH="$dir:$PATH" python3 -I "$GITHUB_WORKSPACE/tools/migration.py" <<<yes; then exit 1; fi
  test -f ./injected
  rm ./injected
  test "$(fixture verify-old)" = "$keys"
fi
sudo python3 -I "$GITHUB_WORKSPACE/tools/migration.py" <<<yes
grep -Fq "$panel" docker-compose.yml
test "$(fixture verify)" = "$keys"
test "$(fixture change)" = "$keys"
if [[ $backend == sqlite ]]; then
  sudo cmp "$GITHUB_WORKSPACE/script.sh" /usr/local/bin/marzneshin
  test "$(sudo cat repository)" = "$GITHUB_REPOSITORY"
  sudo marzneshin status
  sudo marzneshin cli admin list | grep fixture
fi
sudo bash /var/backups/marzneshin/current/rollback.sh
test "$(fixture restored)" = "$keys"
test "$(docker inspect -f '{{.Image}}' "$(docker compose ps -q marzneshin)")" = "$(docker image inspect -f '{{.Id}}' "$legacy")"
if [[ $backend != sqlite ]]; then
  test "$(docker compose ps -q db)" = "$db_id"
fi
if [[ $backend == sqlite ]]; then
  sudo cmp "$dir/original" /usr/local/bin/marzneshin
  sudo test ! -e "$config/repository"
fi
