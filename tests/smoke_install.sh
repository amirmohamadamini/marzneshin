#!/usr/bin/env bash
# This test installs real services on a disposable GitHub-hosted VM only.
set -euo pipefail
[[ ${GITHUB_ACTIONS:-} == true && ${RUNNER_ENVIRONMENT:-} == github-hosted ]]
[[ -z ${DOCKER_HOST:-} && $(docker context inspect -f '{{.Endpoints.docker.Host}}') == unix:///var/run/docker.sock ]]
docker compose version
fixture=$(mktemp -d)
trap 'rm -rf -- "$fixture"' EXIT

# Serve the PR's management script instead of master. The installer uses
# real Compose, published images, upstream config downloads and sudo.
cat > "$fixture/curl" <<'STUB'
#!/usr/bin/env bash
set -eu
case "$2" in
    https://api.github.com/repositories/1493312758)
        printf '{"full_name":"%s"}\n' "$GITHUB_REPOSITORY" ;;
    "https://raw.githubusercontent.com/$GITHUB_REPOSITORY/master/script.sh")
        cp script.sh "$4" ;;
    *) exec /usr/bin/curl "$@" ;;
esac
STUB
chmod +x "$fixture/curl"
install_fixture() {
    PATH="$fixture:$PATH" SHELL=/bin/bash script -qec 'bash <(cat install.sh)' /dev/null
}
install_fixture
curl -fsS --retry 30 --retry-connrefused --retry-delay 2 http://127.0.0.1:8000/dashboard/ >/dev/null
sudo cmp script.sh /usr/local/bin/marzneshin
sudo test -s /var/lib/marzneshin/db.sqlite3
script -qec 'sudo marzneshin cli --help' /dev/null >/dev/null

config=/etc/opt/marzneshin
sudo sha256sum "$config/.env" "$config/docker-compose.yml" /var/lib/marznode/xray_config.json > "$fixture/before"
if install_fixture > "$fixture/retry" 2>&1; then
    echo "A repeated install must refuse existing files." >&2
    exit 1
fi
grep -q 'Existing installation files found' "$fixture/retry"
sudo sha256sum -c --status "$fixture/before"
