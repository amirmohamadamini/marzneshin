# Marzneshin

Marzneshin manages VPN users, subscriptions, traffic limits and Marznode servers from one dashboard. This [fork of Marzneshin](https://github.com/marzneshin/marzneshin) adds per-admin statistics, traffic budgets and manual user cleanup.

## New installation

On a fresh Linux server with Bash, Python 3 and curl, run the SQLite installer.

```bash
bash <(curl -fsSL -H 'Accept: application/vnd.github.raw+json' 'https://api.github.com/repositories/1493312758/contents/install.sh?ref=master')
```

Once the panel starts, run `sudo marzneshin cli admin create --sudo`. Configure HTTPS before exposing the dashboard.

## Migrate from upstream

Switch a supported Docker Compose panel directly to v0.8.2 with SQLite, MySQL, MariaDB or PostgreSQL.

```bash
bash <(curl -fsSL -H 'Accept: application/vnd.github.raw+json' 'https://api.github.com/repositories/1493312758/contents/migrate.sh?ref=master')
```

Stop other writers and automatic updates. Keep public access closed until you verify login, subscriptions and traffic. Review the detected project before confirming. The tool backs up the database and changes its schema. See the [migration guide](docs/migration.md) for requirements and custom deployments.

## Roll back

To return to upstream after automated migration, run locally.

```bash
sudo bash /var/backups/marzneshin/current/rollback.sh
```

Rollback drains saved traffic and retains compatible writes. It removes quota and cleanup settings and cannot undo deletions. For suspected corruption, follow the [recovery guide](docs/migration.md#recovery).

## Commands

Use `sudo marzneshin status` or `sudo marzneshin cli --help`. Standard migrations install the fork’s management command. Read the [update and rollback guidance](docs/migration.md#management-command-and-future-updates) before running `sudo marzneshin update`.

## Docs

[Release notes](CHANGELOG.md) · [Development](docs/development.md) · [Upstream documentation](https://docs.marzneshin.org) · [AGPL-3.0](LICENSE)
