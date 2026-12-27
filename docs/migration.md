# Move from upstream Marzneshin to this fork

For an existing [Marzneshin](https://github.com/marzneshin/marzneshin) installation, **keep the database, configuration, and Marznode services. Change only the panel image.** Schedule a short panel outage. Do not run `install`, `uninstall`, or a full-stack `update` during the switch.

These steps use Linux, Bash and Docker Compose v2 with the upstream installer's default project. For a custom deployment, use your original project name, Compose files, environment and mounts throughout. If you run from source, follow the compatibility and backup checks below and rehearse the switch on an isolated copy before changing production.

## Direct upgrade to v0.8.2

```bash
bash <(curl -fsSL -H 'Accept: application/vnd.github.raw+json' 'https://api.github.com/repositories/1493312758/contents/migrate.sh?ref=master')
```

Use a trusted Linux host with Bash, curl, GNU tar, Python 3 with SQLite, sudo or root and Docker Compose v2 on the default local socket. Review the [launcher](../migrate.sh) before granting root access. It downloads the current master branch and pins the [v0.8.2 panel](../CHANGELOG.md#v082) by digest.

### Supported deployments

The running upstream panel must use revision `57eba0a293f2`, a single Compose file with adjacent `.env`, host networking, IPv4 loopback access and one writable panel data bind at `/var/lib/marzneshin`. The tool reads the live service settings privately.

| Database | Expected configuration |
| --- | --- |
| SQLite | `sqlite:////var/lib/marzneshin/db.sqlite3` on persistent storage |
| MySQL or MariaDB | `mysql+pymysql` or `mariadb+pymysql` with transactional InnoDB tables |
| PostgreSQL | `postgresql+psycopg` |

Server databases must run in the same Compose project with a persistent data mount, a port published on 127.0.0.1 and matching database credentials in the service environment. Use the standard database images and a simple URL without query parameters. For managed databases, remote servers, custom networking or mounts, use the [manual procedure](#check-compatibility-first).

### Before confirming

Close public access, stop other writers, disable automatic updates and back up external certificates, proxies and integrations. Keep free space for multiple database copies, panel storage and the original image. The script selects a single project or asks which one to migrate. It rehearses upgrade and downgrade on an isolated copy. Only the panel is stopped for the final backup and switch. Keep the database service running.

Each switch creates a private directory under `/var/backups/marzneshin/` with the previous image, Compose project, panel data and either a native SQLite snapshot or a database dump. Database server files are excluded from the panel copy. Secure the backup off-host. Verify admin login, counters, nodes and existing subscription links before reopening traffic.

## Management command and future updates

For the standard project `marzneshin`, Compose file `/etc/opt/marzneshin/docker-compose.yml` and data directory `/var/lib/marzneshin`, the migration backs up the old command, installs this fork’s `/usr/local/bin/marzneshin` and saves the publishing repository in `/etc/opt/marzneshin/repository`. Unknown scripts and symlinks require manual review. Custom projects keep their existing management tools. Do not use an upstream updater on a fork deployment.

Run `sudo marzneshin status` and `sudo marzneshin cli admin list` to check the switch. Migration uses the tested v0.8.2 digest. Once v0.8.3 is published, run `sudo marzneshin update` to get its CLI fixes. The command checks the fork’s GHCR image and refreshes the management script from the saved repository. It leaves the database and node services running. Newer stable versions use the fork's latest tag. Keep explicit nightly deployments on their own channel.

Use the saved migration rollback **before further updates**. It restores the prior management files or removes the ones created by migration. Later updates may change the script, Compose or schema and require manual recovery. Always take a fresh backup before updating.

## Recovery

If discovery fails, verify the project with `sudo docker compose ls`. Confirm that the running service matches its files and uses the expected persistent database. For a revision, protocol, key or integrity failure, investigate the source before retrying. Never bypass checks by stamping a revision or deleting rows.

After a failed switch the tool attempts to restart the old panel. If the switch was interrupted or you need to reverse it, first ensure the migration process has ended. Run the saved command on the same host without downloading anything.

```bash
sudo bash /var/backups/marzneshin/current/rollback.sh
```

Rollback stops the panel and saves another native backup before downgrading the current database. It drains pending traffic with v0.8.2 and retains compatible writes. Downgrade drops quota settings, quota counters and cleanup metadata and may reactivate eligible quota-paused users. It cannot undo deletions or recover uncommitted traffic. Do not run after another upgrade or on a damaged database. If recovery detects partial schema changes, keep the panel offline and reconcile the backups manually.

The `current` link identifies an active switch and prevents another migration. Successful rollback removes the link and retains the uniquely named backup. If the previous image was pruned, run `sudo docker load -i /var/backups/marzneshin/current/image.tar` before retrying. If Compose or `.env` has changed, compare it privately with the backup and reconcile changes before running the helper again.

If recovery fails, keep access closed and retain the backup, local images and current files. Resolve Docker access, storage or port conflicts before retrying. If the helper is missing or the database needs restoration, [recover manually](#roll-back) using the saved deployment and image. Restore a snapshot to separate storage and reconcile subsequent writes before resuming service. Never overwrite the live database with an old snapshot.

## Operational notes

`TELEGRAM_PROXY_URL` accepts `socks5://`, `socks4://` and `http://` proxies with optional credentials. The new optional `TELEGRAM_API_BASE_URL` sends Bot API requests to another host, such as a self-hosted Bot API server or a relay that forwards to `api.telegram.org`. The relay receives the bot token, so use only one you control. It must use HTTPS, except on localhost. Invalid values turn Telegram notifications off with a log message instead of failing startup.

If a reported user no longer exists, the panel preserves the raw node total and credits only existing users. This can cause node totals to exceed the sum of user rows. A failed manual restart triggers synchronization recovery. Check the backend configuration before retrying a timed-out request.

### Hosts with a deleted hop

When a host in another host's chain is deleted, the chained host is left out of subscriptions. The API lists only its remaining hops in `chain_ids`. Editing the host in the dashboard, or sending the same `chain_ids` again, keeps it left out.

The dashboard has no chain editor, so repair the chain with `PUT /api/inbounds/hosts/{id}`. This request replaces the whole host, so send all its other fields as `GET` returns them.

- To replace the chain, send the new list in `chain_ids`.
- To clear the chain and send the host directly, set `chain_ids` to `null`. An empty list does this too, unless `GET` already shows an empty list.
- To keep only the remaining hops, first send `null` together with `"is_disabled": true`, so the host is not sent without its hops in between. Then send the remaining hops with `"is_disabled": false`.

## v0.8.2 upgrade

For v0.8.1, take the backups below and retain the old image. Use the v0.8.2 release digest for the panel and keep the existing database URL and mounts. Stop all previous panel writers before starting the new image. Check revision `61b7ca2de5f4` after startup. If your nightly already uses this revision, no additional schema upgrade is required.

The upstream migration examples later in this guide target v0.8.1. They remain an alternative for manual deployments. The automated command above goes directly to v0.8.2. The v0.8.1 image-only rollback procedure applies only before the schema upgrade. See [database revisions](#database-revisions) before reverting v0.8.2.

### Development builds after v0.8.1

### Browser security headers

The panel now blocks iframe embedding, including same-origin frames. Open the dashboard and subscription pages directly. Dashboard scripts must come from the panel origin. Serve JavaScript and CSS with the correct MIME types and avoid relying on the Referer header. Custom subscription templates and API documentation keep their existing script loading behavior. Check reverse proxies for conflicting header policies before upgrading.

This change requires no database migration. Restore the previous image and matching dashboard assets to roll back the header change.

### Dependency refresh

The dependency refresh after commit `771fc5b` does not change the database revision (`61b7ca2de5f4`), password format, signing key or node protocol. Before upgrading, back up persistent data, record the current image digest and retain the prior build. A moving tag alone cannot identify your previous image. Keep the existing database URL and storage mounts. For source installations use a fresh Python 3.15 environment (3.15.3 or later in that series) and rebuild the dashboard with Node 24, pnpm 9 and the matching frozen lockfile. Keep the Python 3.12 environment and its dashboard assets intact for rollback to `c8c4943`. Reinstall custom extensions for the new interpreter.

To roll back this refresh alone, stop the candidate and restart the prior build with its matching dependencies and dashboard on the same revision. Check admin login, user counts and node status. Do not mix Python packages or frontend assets from the two builds. Returning to an older schema (including v0.8.1 or the quota-only nightly) still requires the separate stop, drain and downgrade procedure below.

The runtime image changes from Debian slim to Alpine 3.25 with musl. The image runs Alembic and starts Python directly without a shell. Use Python 3.14 for container extensions. Check any custom entrypoints, health checks or native extensions that depend on Bash, Debian tools or hard-coded Python paths before switching. Python runs from `/opt/venv`. Install musllinux wheels for custom native extensions. Do not copy a previous virtual environment into the new container.

### Service permissions

Service list and detail responses now return only the requesting admin's user IDs to regular admins, including those with access to all services. Assigned services can be opened individually. Integrations needing a cross-owner view must use an authorized sudo account. These access changes require no additional schema migration.

### Optional non-root panel

Default Compose settings are unchanged. To evaluate the panel under a non-root identity, use `docker compose -f docker-compose.yml -f docker-compose.nonroot.yml config --quiet` on a staging copy. Use the same two files when starting the staging instance. The override applies only to the panel. It drops Linux capabilities, disables privilege escalation, makes the root filesystem read-only and provides temporary storage under /tmp.

Set `SQLALCHEMY_DATABASE_URL` explicitly to the existing database in the Compose environment. For SQLite use an absolute path on persistent storage. Verify the panel UID and GID (both default to 10001, configurable with `MARZNESHIN_UID` and `MARZNESHIN_GID`) can write to the database and its directory and read certificates and custom templates. Use writable mounts for any Unix socket or file logging. Avoid making private files world-readable. Back up first and test permissions on a copy. To revert the runtime settings, omit the override and recreate just the panel using the original Compose file and database. Schema rollback is separate.

### Database revisions

Revision `c71f0a9d5e28` clears the subscription support link if it is still the original `t.me/support`, which does not belong to your panel. Links you set yourself stay. A downgrade does not bring the old value back.

Revision `8e4b7d1c3a52` adds two columns for [node certificates](#node-certificates). Startup runs the upgrade. To roll back, stop the panel and run `alembic downgrade 5d2a8c6e9f13` with the new image before starting the older one. This forgets the stored certificates.

Revision `162f0baf374f` adds an optional `proxy_url` to each node. Existing nodes get no proxy and keep connecting directly. Startup runs the upgrade. To roll back, stop the panel and run `alembic downgrade 61b7ca2de5f4` with the new image before starting the older one. This removes every saved node proxy.

Revision `61b7ca2de5f4` adds manual cleanup. Back up the database before upgrading. No scheduled deletion runs. Existing users start unprotected and their earlier disable and traffic-limit dates remain unknown. Duration filters skip unknown dates. Fixed expiration dates remain usable. The legacy bulk expiration endpoint now skips protected accounts, automatic-reset accounts and users paused by admin quotas. Review protected users before using the admin-wide filter, which includes active accounts and accounts with unknown dates.

To return to the quota build, follow the stop and drain steps below and use `alembic downgrade 27d1f6c2a8b3` for the final command. This removes cleanup protection flags and tracking dates. A schema downgrade cannot restore removed accounts. Retain a separate backup before confirming any removal.

The stable v0.8.1 instructions below still apply to that release. For builds containing revision `bc728ddc061e`, back up the database, stop any other panel processes and run the new image. Its startup runs `alembic upgrade head`. Source installations must run that command before starting the panel. Revision `bc728ddc061e` adds `pending_usage`. Revision `27d1f6c2a8b3` adds admin quotas. Existing admins remain unlimited. No historical traffic is billed retroactively. Review finite user allowances before enabling allocated mode. See [admin quotas](development.md#admin-quotas). No node upgrade is required. Run a single panel recorder per database.

**Back up before rollback.** Downgrading past the quota revision deletes quota settings and counters and restores eligible users suspended by quotas. To keep pending traffic recovery and remove only quotas, use target `bc728ddc061e` in the last command. For rollback to v0.8.1, stop the panel and keep the database running. Using the **new** image or source environment with the same database configuration, drain saved samples and downgrade before starting the previous image. For example, with the Compose service named `marzneshin`, run these commands while it still points at the new image.

```bash
docker compose stop marzneshin
docker compose run --rm --no-deps marzneshin python -c 'import asyncio; from app.tasks.record_usages import drain_pending_usage; raise SystemExit(bool(asyncio.run(drain_pending_usage())))'
docker compose run --rm --no-deps marzneshin alembic downgrade 57eba0a293f2
```

Stop if either command fails. Downgrade refuses to drop a table with pending samples. Resolve the database error and drain again. Do not truncate pending records. After a successful downgrade, restore the previous image and verify counters. The recorder can only recover samples already saved by the panel. Usage received just before a crash can still be lost before the first database commit. Recovery preserves lifetime usage across quota resets and excludes samples from before the reset from current usage. Deleted nodes cannot receive hourly rows, but their saved samples still contribute to existing user counters.

Optional slow-query warnings are disabled by default. To enable them, set `SQLALCHEMY_SLOW_QUERY_MS=250` and restart. Remove the setting or set it to zero to disable them.

### Panel address and TLS

The default `UVICORN_HOST="0.0.0.0"` is unchanged and accepts connections from any network, without encryption unless `UVICORN_SSL_CERTFILE` and `UVICORN_SSL_KEYFILE` are set. The panel log warns about this at startup. With a TLS reverse proxy on the same host, set `UVICORN_HOST="127.0.0.1"` in `.env` and restart. First check that the panel and the subscription links open through the proxy, because direct access to the port ends.

## Installed files and passwords

The installer takes its Compose files, `.env.example` and the sample Xray config from this repository. New directories are readable by root only. `docker-compose.yml` and `.env` have mode 600, and a new SQLite database can only be read by the user that runs the panel. Docker Compose needs `sudo` to read these files.

`sudo marzneshin update` finds the publishing repository by its permanent GitHub number, saved in `/etc/opt/marzneshin/repository_id`, so renaming the repository does not break updates. It stops if the saved name belongs to another repository, and shows the current name of the publisher to use instead. If you installed from your own fork before this file existed, confirm it once with `sudo MARZNESHIN_REPO=owner/repository marzneshin update`.

An update still runs the old command and installs the new one at the end. Run `sudo marzneshin update` a second time after updating to v0.8.3. Only then does it warn about an old default database password and remove access for other users from existing SQLite files, if the panel runs as root. It does not change directories, certificates or the files of a [non-root panel](#optional-non-root-panel). To tighten older files by hand, run the following. Skip the data directory if a reverse proxy reads a socket or certificates there as another user.

```sh
sudo chmod 600 /etc/opt/marzneshin/.env /etc/opt/marzneshin/docker-compose.yml
sudo chmod 700 /etc/opt/marzneshin /var/lib/marzneshin /var/lib/marznode
```

### Database passwords

New MySQL and MariaDB installations get two random passwords in `/etc/opt/marzneshin/.env`. The panel uses its own account with `DB_PASSWORD`. `DB_ROOT_PASSWORD` is for administration. They take effect only when the database is created. Changing `.env` later does not change them inside the database.

Older installers used the same published root password on every server. `marzneshin update` and the panel log warn about it. Change it as soon as possible with these steps, as root in Bash. They cause a short outage. For custom deployments, adjust the project name and the files.

```bash
cd /etc/opt/marzneshin
umask 077
client=$(docker compose -p marzneshin exec -T db sh -c 'command -v mariadb || command -v mysql')
dump=$(docker compose -p marzneshin exec -T db sh -c 'command -v mariadb-dump || command -v mysqldump')

# 1. Back up the database and the settings.
backup=$(mktemp -d /var/backups/marzneshin-password.XXXXXX)
cp -p docker-compose.yml .env "$backup"
docker compose -p marzneshin stop marzneshin
docker compose -p marzneshin exec -T db "$dump" -uroot -p12341234 --single-transaction --routines --events marzneshin > "$backup/database.sql"
tail -n 1 "$backup/database.sql"   # must say: Dump completed

# 2. Save a new password in .env and set it inside the database.
password=$(od -An -N32 -tx1 /dev/urandom | tr -d ' \n')
printf '\nDB_ROOT_PASSWORD=%s\n' "$password" >> .env
chmod 600 .env docker-compose.yml
printf "ALTER USER IF EXISTS 'root'@'%%' IDENTIFIED BY '%s';\nALTER USER IF EXISTS 'root'@'localhost' IDENTIFIED BY '%s';\n" "$password" "$password" |
  docker compose -p marzneshin exec -T db "$client" -uroot -p12341234

# 3. Read the password from .env in the connection URL and the database service.
sed -i -E 's/:12341234@/:${DB_ROOT_PASSWORD}@/; s/(ROOT_PASSWORD:) *["'\'']?12341234["'\'']?$/\1 "${DB_ROOT_PASSWORD}"/' docker-compose.yml
grep -n 12341234 docker-compose.yml   # must print nothing; edit a custom healthcheck by hand
docker compose -p marzneshin up -d

# 4. Verify after about 30 seconds: "Access denied" for the old password.
docker compose -p marzneshin exec -T db "$client" -h 127.0.0.1 -uroot -p12341234 -e 'SELECT 1'
```

The `ALTER USER` statements cover the root accounts that the official images create. List others with `SELECT user, host FROM mysql.user`. Then check that you can log in and that traffic counters move. Older panel images work with the new password too. To return to the old settings, restore the password in the database first and then the two saved files. Keep the backup private and delete it when it is no longer needed. If untrusted people could use this server or its VPN before the change, also set new admin passwords and review the list of admins.

### Private destinations in Xray

The sample Xray config sends connections to private addresses to `block`. With `"domainStrategy": "AsIs"`, as in older samples, Xray compares such rules only with destinations given as an address, not with names. The current [sample](../deploy/xray_config.json) uses `IPOnDemand` and blocks `localhost` names. Your own config is never overwritten, so change it in the dashboard or in `/var/lib/marznode/xray_config.json`:

1. Set `routing.domainStrategy` to `"IPOnDemand"`. Xray then resolves a name when it reaches a rule with an `ip` condition.
2. Keep the rule for `geoip:private` before any rule that sends traffic out.
3. Add a rule for `"domain": ["domain:localhost", "domain:localdomain"]` with `"outboundTag": "block"`.

Do the same on every node. This is one layer of protection, because a name can resolve differently when Xray connects. Keep strong passwords on local services as well. Xray 25.2.21, the version in the current node image, needs these rules. Newer Xray versions also block private addresses in the `freedom` outbound by default.

### Mutual TLS for the local node

By default the panel reaches the node on the same host over a plain connection on `127.0.0.1:53042`, which any local program can use too. As an option, let both sides prove who they are with certificates:

```sh
sudo marzneshin node-tls
```

The command saves the panel certificate as `/var/lib/marznode/client.pem`, turns on TLS for the `marznode` service in `docker-compose.yml`, switches the local node in the panel to the `grpclib` connection and restarts both. VPN connections of this node drop for a moment. It needs the standard installation and a panel version with `marzneshin cli node`. If it stops halfway, fix the reported problem and run it again. If you use `NODE_TLS_CA_FILE`, the generated node certificate must be trusted by that file too.

To go back, restore `docker-compose.yml.before-node-tls` as `docker-compose.yml`, set the connection of the node to `grpcio` in the dashboard and run `sudo marzneshin restart`.

## Subscription templates in the panel

Revision `3c9e1f7a2b64` adds the `subscription_templates` table and three nullable host columns: `xray_template_id`, `sing_box_override` and `clash_override`. Existing installs behave as before until an admin saves a template. The `*_SUBSCRIPTION_TEMPLATE` files in `.env` still apply when no panel default exists for a format. A panel default takes priority over them once set.

To roll back, stop the panel and run `alembic downgrade 162f0baf374f` before starting the older image. The downgrade drops saved templates and host overrides. Export any templates you want to keep first.

## Subscription rules by app version

Revision `5d2a8c6e9f13` adds one subscription rule for v2rayNG 2.4.8 and newer, which no longer reads the `vnext` form of Xray configs. The rule goes right above the stock v2rayNG rule and only if that rule was never edited. Otherwise add it under Settings: pattern `^v2rayNG/`, from version `2.4.8`, result `xray`, Xray format flat, above your other v2rayNG rules. If you added a temporary rule that sends those versions links, remove it, because the first matching rule wins. All other rules keep working unchanged.

To roll back, stop the panel and run `alembic downgrade 3c9e1f7a2b64` before starting the older image. The downgrade removes every rule that has a version, because an older panel would apply it to all versions of the app. It also removes the template and Xray format from the other rules.

## Admin passwords and rollback

The direct bcrypt implementation accepts existing panel hashes without rewriting them. No password reset or database migration is required. Newly set passwords use the same bcrypt format and cost as v0.8.1. As before, only the first 72 UTF-8 bytes affect bcrypt verification. Check an existing admin login after upgrading. If rolling back, keep the current database and use the most recent password, including any change made after the upgrade. For a source rollback, reinstall the dependencies from the older revision.

### Login limit and password length

After 10 failed logins within five minutes for the same client and username, the panel answers 429 with a `Retry-After` header, even to the correct password. An IPv4 client counts by its full address and an IPv6 client by its /64 network, because one visitor usually has the whole block. IPv4-mapped addresses such as `::ffff:192.0.2.1` count as IPv4. A successful login clears the count. After 100 failed logins within five minutes for any usernames, a client gets 429 for all of them. This second limit does not apply to private, carrier-grade NAT (`100.64.0.0/10`) and loopback addresses or a Unix socket, because all visitors behind a reverse proxy can share one. The count is kept in memory, so restarting the panel also clears it.

The panel reads the client address from `X-Forwarded-For` only when the reverse proxy connects from `127.0.0.1`. For a proxy on another address, set the `FORWARDED_ALLOW_IPS` environment variable of the panel to the exact address the proxy connects from, such as `172.18.0.2`. Separate several proxies with commas. Address ranges are not supported. Without this setting all visitors share the proxy's address, and one of them can block logins for an admin's username.

Behind a CDN, all visitors have the CDN's address, so one of them can block logins for everybody. Let the reverse proxy restore the real client address first. In nginx, add one `set_real_ip_from` line for each address range that the CDN publishes, and set `real_ip_header` to the header the CDN sends, such as `CF-Connecting-IP` for Cloudflare. Do not accept that header from any other address.

Never set `FORWARDED_ALLOW_IPS` to `*`. The panel then trusts the first `X-Forwarded-For` value, which a visitor can fake to avoid the login limit. With an exact address it uses the last value that is not a trusted proxy. The proxy must add the visitor's address to the header or overwrite it.

A panel behind a Unix socket (`UVICORN_UDS`) sees no client address, so all visitors share one login limit per username. To tell them apart, let the panel listen on `127.0.0.1` and connect the proxy to that port instead.

Admin sessions belong to the stored password they were created with. They end when the password is changed or the account is deleted and created again. Tokens from versions before v0.8.3 are refused, so every admin logs in once after the update and API integrations need a new token. Going back to an older version needs no further login, because it accepts the new tokens.

Passwords set in the dashboard, the API or the CLI need at least 8 characters, including `SUDO_PASSWORD` for `admin import-from-env`. Shorter passwords that already exist keep working until they are changed.

### User limits

New and changed users accept a `usage_duration` from 1 to 3,153,600,000 seconds (100 years) and a `data_limit` from 0 to 1,125,899,906,842,624 bytes (1 PiB, with 0 for unlimited). Requests outside these limits get 422, as does an edit that would leave a user without a valid expiry. Check integrations that send `usage_duration: 0` or very large values. Leave out `usage_duration` for users that never expire.

Stored users are not changed. A stored value outside these limits keeps working and must be corrected the next time that field is sent. A user with a fixed expiry but no date counts as expired. A user that starts on first use without a duration expires on first use.

### Access rules for admins and nodes

Check integrations and resellers for these changes:

- Admins without **Modify users access** can only view their users. Creating users now gets 403 too.
- `DELETE /api/admins/{username}` and `marzneshin cli admin delete` refuse an admin who still owns users. Transfer each user with `PUT /api/users/{username}/set-owner?admin_username=...` or remove them. Removed users do not count.
- Taking a service away from an admin does not change existing users at once. A user loses the service the next time that admin edits the user.
- `is_sudo` together with `"enabled": false` gets 422 on creation, edit and promotion. The switch never blocked sudo accounts. A sudo account stored as disabled can still log in. To end its access, remove its sudo role in the CLI and then disable it, or delete it.
- Disabling or deleting a node sends it an empty user list first. The same goes for the old server when a node gets another address or port. If that fails within five seconds, the node's message or the reply to `DELETE /api/nodes/{id}` names the server, and its users can stay connected until Marznode is stopped there. If the new address leads to the same server, its users disconnect until the panel has connected again. Restarting the panel or changing only the name, proxy or usage coefficient of a node keeps its users connected.

## Node connections and rollback

The TLS option requires no node upgrade. Leave `NODE_TLS_CA_FILE` unset to retain the previous behavior. The panel then does not verify the identity of a `grpclib` server. This setting does not affect plaintext `grpcio`.

To enable verification, first provision **every** `grpclib` node with a server certificate whose subject alternative name matches its configured DNS name or IP address. Marzgo v0.1.2's autogenerated certificate lacks this field. Mount a PEM bundle of trusted issuers read-only inside the panel, set `NODE_TLS_CA_FILE` to its path and restart the panel. Keep the existing panel client certificate. Check connectivity and user synchronization on every node. Invalid files can prevent initialization and mismatched identities fail the handshake. To roll back, remove the variable entirely and restart the panel.

### Node certificates

Without `NODE_TLS_CA_FILE`, the panel trusts the certificate that a `grpclib` node shows on the first connection after this update and stores its SHA-256 fingerprint. From then on it sends requests only to a server with this certificate. The dashboard shows the fingerprint under **Nodes → choose a node → Info**. To compare it with the one on the node, run there:

```sh
openssl x509 -in <SSL_CERT_FILE of the node> -noout -fingerprint -sha256
```

Marznode creates a certificate when the files in `SSL_CERT_FILE` and `SSL_KEY_FILE` are missing. In a container, set both to a mounted path such as `/var/lib/marznode/server.cert` and `/var/lib/marznode/server.key`. Otherwise every update of the node container creates a new certificate that you must accept.

Reinstalling a node or replacing its certificate creates a new fingerprint. The node then becomes unhealthy with the text "Certificate changed", and its users stay as they were. If you expected the change, accept the new certificate in the same place or with `POST /api/nodes/{id}/accept-certificate` and the body `{"fingerprint": "<refused_fingerprint>"}`. If you did not expect it, check the server and the network path first. Changing the address of a node to another server needs the same step.

With `NODE_TLS_CA_FILE`, the panel relies on the trusted issuers instead, so certificates can be renewed without this step.

The `grpcio` connection has no encryption. It can be chosen only for a node on the panel's own host. Nodes that already use it over a network keep working and cause a warning in the panel log at startup. Switch them to `grpclib`.

### Node proxies

A `grpclib` node can be reached through a SOCKS5, SOCKS4 or HTTP CONNECT proxy, set in the node dialog or with `proxy_url` in the node API (for example `socks5://user:password@proxy-host:1080`). Use it when the panel cannot reach a node's address directly. The proxy carries only TCP: TLS and gRPC still run end to end between panel and node. The proxy cannot read user keys once the panel knows the node: after the first connection stored its [certificate](#node-certificates), or with `NODE_TLS_CA_FILE`. On the first connection without that file, a dishonest proxy can pretend to be the node. Compare the certificate then. SOCKS5 resolves node host names on the proxy. No node upgrade is required. `grpcio` nodes are plaintext and cannot use a proxy. Node responses show the proxy with its password masked. Sending the unchanged masked value back keeps the saved password. A masked value with a different scheme, user, host or port, or one that no longer matches the saved proxy, is refused with a request to type the password again, so a saved password never moves to another proxy. If a node's proxy was edited with a changed address under an earlier build of this version, its stored password may have become the literal text `***`; type the real password again. A password that really is `***` must be written percent-encoded, as `%2A%2A%2A`. An empty value or `null` removes the proxy. Ports must be between 1 and 65535. Leaving the field out keeps it unchanged.

Check the panel logs for snapshot, update stream and traffic polling errors by node ID. A successful connection alone does not confirm individual updates. Check node logs for rejected inbound tags.

## Check compatibility first

| Check | What to expect in v0.8.1 |
| --- | --- |
| Database | Upstream [v0.7.4](https://github.com/marzneshin/marzneshin/tree/v0.7.4) and [d3b25e2](https://github.com/marzneshin/marzneshin/commit/d3b25e23c4977c63eacc6aca591e0cdf0c2bcd68) share the fork's migration history and Alembic head `57eba0a293f2`. No data conversion is needed at this revision. |
| Protocols | Hysteria2, TUIC, ShadowTLS and WireGuard rows can still load, but subscriptions omit affected hosts and entire chains containing them. The `/sub/{username}/{key}/wireguard` endpoint is gone. Move affected users to VMess, VLESS, Trojan, Shadowsocks or Shadowsocks 2022 inbounds supported by their clients before switching. |
| Clients | The sing-box subscription format still works with supported Xray inbounds. Preserve your public hostname, reverse proxy, subscription prefix and keys so existing links continue to work. |
| Templates | Custom templates take precedence over the bundled page. HTML now autoescapes by default. Check custom links, copy buttons and QR codes. The built-in panel and subscription page serve assets locally. If you copy the bundled QRCode.js script into a custom template, keep its full MIT notice in the script. Custom templates may still load external resources. |

### 1. Identify the running panel

Use the same Bash session for the commands below. Run one step at a time and stop if a command fails. Inspect the active Compose project before stopping anything.

```bash
cd /etc/opt/marzneshin
dc() { sudo docker compose -p marzneshin -f /etc/opt/marzneshin/docker-compose.yml "$@"; }
dc ps
panel=$(dc ps -q marzneshin)
sudo docker inspect --format '{{.Config.Image}} {{.Image}}' "$panel"
sudo docker inspect --format '{{range .Mounts}}{{println .Destination "←" .Source}}{{end}}' "$panel"
dc exec -T marzneshin alembic current
```

Stop here if the panel is missing, the revision is unknown or newer, or you cannot identify the live database. For an older revision, rehearse the upgrade and restore on a copy first. The image runs `alembic upgrade head` automatically on startup. Never force a revision with `alembic stamp` to bypass a mismatch.

Check `SQLALCHEMY_DATABASE_URL` in the active service environment and `.env` privately. Compose's `environment` can override `env_file`. Do not share credentials or unredacted Compose output.

> **SQLite users:** The [upstream installer](https://github.com/marzneshin/marzneshin-deploy/blob/master/docker-compose-sqlite.yml) and [this one](../deploy/docker-compose-sqlite.yml) normally set `sqlite:////var/lib/marzneshin/db.sqlite3`. Replacing the whole Compose file with the [repository sample](../docker-compose.yml) can lose this setting. The default relative URL `sqlite:///db.sqlite3` points inside the container at `/app/db.sqlite3`. If the live database is in the container layer, stop the panel, copy the database and any journal/WAL files to persistent storage, then verify the mount and absolute URL **before recreating the container**.

### 2. Pull the fork and save the old image

The published image supports Linux AMD64 and ARM64. Use the versioned panel image from the publishing repository. If the registry requires authentication, use the matching architecture archive and checksum from the GitHub release as described in the [release notes](../CHANGELOG.md). After loading the archive skip the pull and check the local image ID instead of the registry digest.

The commands below use GitHub Container Registry (GHCR) by default. To use the stable Docker Hub mirror, replace the first two lines with `fork="docker.io/amiramini/marzneshin:v0.8.1"`. Use the same image reference in Compose in step 4. Nightly images are available only on GHCR.

```bash
read -r -p 'Publishing GitHub repository (owner/repository): ' source_repo
fork="ghcr.io/${source_repo,,}-panel:v0.8.1"
sudo docker pull "$fork"
sudo docker image inspect --format '{{index .RepoDigests 0}}' "$fork"
rollback="marzneshin-local:before-fork-$(date +%Y%m%d%H%M%S)"
sudo docker image tag "$(sudo docker inspect --format '{{.Image}}' "$panel")" "$rollback"
echo "$rollback"
```

Record the rollback tag and the pulled digest outside this shell. Verify that the SHA-256 digest matches the target release notes for either registry. To pin the image, replace the version tag with `@sha256:…` using the full verified digest. If the pull or verification fails, leave the old panel running.

The repository sample reads `MARZNESHIN_IMAGE` and `MARZNODE_IMAGE` from the Compose environment. Set `MARZNODE_IMAGE` to the current node image if you use the sample. If you already use that sample with variable substitution, set `MARZNESHIN_IMAGE` to the full verified panel image reference in the Compose project’s local `.env` file. Existing installed Compose files with a literal image reference need no new variable. Keep the existing file when upgrading.

### 3. Stop writes and back up

Pause automatic updates and other panel replicas or writers. The following commands assume the default directories. Record current user counts, traffic totals and node status. Keep a protected copy of the backups off the server.

```bash
sudo mkdir -p /var/backups &&
  backup=$(sudo mktemp -d /var/backups/marzneshin-XXXXXXXX) &&
  echo "$backup" &&
  sudo cp -a /etc/opt/marzneshin "$backup/config" &&
  dc stop marzneshin
```

Record the backup path. If any step fails, stop and resolve it before proceeding.

- **SQLite with the verified default bind mount:** while all writers are stopped, run `sudo cp -a /var/lib/marzneshin "$backup/panel-data"`. This includes the database and its sidecar files. Check the copied database with `sudo sqlite3 -readonly "$backup/panel-data/db.sqlite3" 'PRAGMA integrity_check;'` and expect `ok`.
- **MySQL, MariaDB or PostgreSQL:** keep the database running and take a consistent logical backup with `mysqldump`, `mariadb-dump` or `pg_dump` using your deployment's database name and credentials. Test restoration into an isolated database. Copying a live database directory such as `/var/lib/marzneshin/mysql` is insufficient.
- Back up any other mounted templates, certificates, keys, proxy settings and node configuration, including `/var/lib/marznode` if used. Verify the backups can be restored. Do not remove volumes or prune the old image.

### 4. Switch only the panel

Edit the existing `/etc/opt/marzneshin/docker-compose.yml` with `sudoedit`. Under `services.marzneshin`, replace only the `image` line with the verified image reference. Replace `owner/repository` below with the lowercase publishing repository you verified in step 2.

```yaml
image: ghcr.io/owner/repository-panel:v0.8.1
```

Keep the original environment, database service, mounts, networking, ports, TLS settings and Marznode image. Validate the file and confirm the resolved panel image before starting it.

```bash
dc config --quiet && dc config --images marzneshin
```

The output can also list database images. If the panel entry matches the image you pulled, start the panel and inspect its logs.

```bash
dc up -d --no-deps --pull never marzneshin
dc ps
dc logs --tail 100 marzneshin
dc exec -T marzneshin alembic current
```

### 5. Verify before reopening access

- Confirm the panel stays up with no migration errors and reports the expected database revision. If it looks like a fresh install, **stop it immediately** and check the database path and mounts. Do not create a replacement admin.
- Sign in with an existing admin. Compare users, traffic, expiry dates, services, hosts and node health with your pre-migration records.
- Open an existing subscription in a browser and refresh it in a real client. Check the expected hosts and chains, copy and QR controls, and custom templates. Keep subscription URLs private.
- Check the Xray editor and logs without saving changes. Confirm monitoring and notifications work, then resume normal traffic and updates.

## Roll back

1. Run `dc stop marzneshin` and pause other writers. Preserve the failed state and any new writes before restoring anything.
2. Restore the original Compose file with `sudo cp -a "$backup/config/docker-compose.yml" /etc/opt/marzneshin/docker-compose.yml` and restore any changed settings from the backup. Set only the panel image to the **recorded local rollback tag**. Verify that it still exists with `sudo docker image inspect "$rollback" --format '{{.Id}}'`.
3. If the schema and stored data remain compatible and healthy, reuse the current database. If the upgrade changed the schema or damaged data, restore the verified pre-migration backup into separate storage and point the old panel there. Reconcile later writes before reopening access. Never start the older application against an incompatible schema.
4. Run `dc config --quiet`, then `dc up -d --no-deps --pull never marzneshin`. Repeat the checks above. Keep the backup until users and subscriptions are confirmed working.

## Returning to v0.8.0 from v0.8.1

The Statistics page and traffic optimizations use existing records. The overview query changes are application-only. They require no database tuning, backfill or persistent cache. For rollback, restore the previous panel build and verify the same owner and reporting period against the healthy current database. No schema or index changes, new required settings or Marznode upgrades are needed. Both versions use Alembic head `57eba0a293f2`. Keep your working v0.8.0 image pinned locally and take the backup described above before switching.

To return, stop the v0.8.1 panel and pause other writers. Confirm the revision and database integrity, then follow the rollback steps above with your saved v0.8.0 panel image and the **current healthy database**. Do not run an Alembic downgrade or restore an older snapshot over newer traffic. Compare user totals, hourly usage and notification settings after restart. The Statistics page is unavailable on v0.8.0.

Save any edits before switching panel versions. Configure reverse proxies to revalidate dashboard HTML and preserve locale query strings. Only content-hashed static files should be cached as immutable. If possible, retain the previous build’s hashed assets during a rolling upgrade. When a tab cannot load a file, check connectivity and save any edits before reloading. Older tabs may lack the reload prompt.

After switching panel versions, reload open dashboard tabs so they use the matching JavaScript bundle. If Statistics shows keys such as `stats.range7`, force a full browser reload and check that your proxy serves the current `/locales/` files. Start at Home if a saved Statistics link no longer opens. Sign in with an existing admin and verify that the Users table and available menus match that account’s permissions.

## Future updates

Changing the image leaves the upstream management script installed. Review any automatic updater before re-enabling it. Use the same panel-only pull and recreate procedure for later releases, checking the release notes under **Releases** in this repository and this guide first. A digest pin must be changed explicitly. Do not use the installer to upgrade an existing deployment.
