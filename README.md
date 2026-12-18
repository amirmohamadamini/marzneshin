# Marzneshin

Marzneshin manages VPN users, subscriptions, traffic limits and Marznode servers from one dashboard. This [fork of Marzneshin](https://github.com/marzneshin/marzneshin) adds per-admin statistics, traffic budgets and manual user cleanup.

## New installation

On a fresh Linux server with Bash, Python 3 and curl, run the Docker Compose installer as root.

```bash
MARZNESHIN_REPO=$(curl -fsSL https://api.github.com/repositories/1493312758 | python3 -c 'import json,sys; print(json.load(sys.stdin)["full_name"])') bash <(curl -fsSL -H 'Accept: application/vnd.github.raw+json' https://api.github.com/repositories/1493312758/contents/script.sh?ref=master) install
```

Once the panel starts, press Ctrl+C to leave the logs. Run `marzneshin cli admin create --sudo` and follow the prompts. Configure HTTPS before exposing the dashboard.

## Migrate from upstream

For the default SQLite installation, run this in Bash on the panel server.

```bash
bash <(curl -fsSL -H 'Accept: application/vnd.github.raw+json' https://api.github.com/repositories/1493312758/contents/migrate.sh?ref=master)
```

Schedule a short outage, pause automatic updates and stop other database writers. Review the detected installation before confirming. The switch keeps your database and nodes at the compatible v0.8.1 panel release. Never run the installer over an existing panel.

Check admin login, node health and an existing subscription before reopening access. For other databases, custom deployments or unsupported protocols, see the [migration guide](docs/migration.md).

For v0.9.0, follow the [separate schema upgrade](docs/migration.md#v090-upgrade) after verifying v0.8.1. The rollback command below works only before that upgrade.

## Roll back

To return to the previous panel after automated migration, run locally.

```bash
sudo bash /var/backups/marzneshin/current/rollback.sh
```

Rollback keeps the current database, including later writes. If you suspect corruption, stop writes and follow the [recovery guide](docs/migration.md#recovery) first.

## Docs

[Release notes](CHANGELOG.md) · [Development](docs/development.md) · [Upstream documentation](https://docs.marzneshin.org) · [AGPL-3.0](LICENSE)
