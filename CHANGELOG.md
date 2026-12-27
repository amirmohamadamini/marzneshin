# v0.8.3

- Restore user listing, status filters and ownership lookup. Export subscription links and configurations from the CLI. Output files are private and existing files are preserved.
- Standard upstream migrations now install the fork management command and remember the publishing repository for updates. Rollback restores the original command. See the [migration guide](docs/migration.md#management-command-and-future-updates).
- Reach a node through an optional SOCKS5, SOCKS4 or HTTP proxy set in its node settings. See [node proxies](docs/migration.md#node-proxies).
- Send Telegram notifications through a Bot API relay or self-hosted server with `TELEGRAM_API_BASE_URL`. `TELEGRAM_PROXY_URL` is now validated and its errors name the real cause.
- Proxy and Telegram URLs are checked more strictly. A node proxy or `TELEGRAM_PROXY_URL` must name a port from 1 to 65535: port 0, ports above 65535 and an empty port after `:` are refused. `TELEGRAM_API_BASE_URL` is refused when it carries user info, even an empty one such as `https://@host`, or a port outside that range. A node already saved with port 0 must be given a valid port the next time it is edited. If either Telegram setting in `.env` is invalid, the panel logs the reason and turns Telegram notifications off. A proxy password that really is `***` must be typed as `%2A%2A%2A`. See [node proxies](docs/migration.md#node-proxies).
- Revision `162f0baf374f` adds the optional node proxy column. Back up the current database before updating.
- Choose a subscription template and Xray format per User-Agent rule, optionally only from an app version up. Revision `5d2a8c6e9f13` adds a rule that fixes Xray configs in v2rayNG 2.4.8 and newer. See [rules by app version](docs/migration.md#subscription-rules-by-app-version).
- Admin login answers 429 for up to five minutes after 10 failed attempts from one client for one username. IPv4 clients count by address, IPv6 clients by /64 network. New admin passwords need at least 8 characters. Existing shorter passwords still work. The admin form no longer drops a new password after refusing it once. See [login limit](docs/migration.md#login-limit-and-password-length).
- Dates sent with a time zone are now converted to UTC when saving users and reading usage. Usage requests return 422 for invalid dates, an end before the start, ranges over 400 days and an end more than 400 days ahead. Without a start they cover the 30 days before the end.
- New users accept only hexadecimal keys of 1 to 64 characters. With `AUTH_GENERATION_ALGORITHM=plain` the key must also be a UUID. Existing keys are unchanged. Keys that are not 32 characters long no longer break subscription links.
- The subscription `/info` response no longer contains `note`, `owner_username` and `sub_last_user_agent`.
- Deleting a node keeps its traffic history without loading it into memory. User usage lists it as "Deleted node".
- Deleting a service or changing its inbounds updates each affected node once, as does enabling or disabling all users of an admin. Renaming a service no longer contacts nodes. Overlapping updates no longer mark a healthy node unhealthy.
- Deleting a host that others chain through no longer fails, and hosts that lost a hop are left out of subscriptions until their chain is changed. Saving such a host with the same chain keeps it left out, and `chain_ids: null` clears the chain. See [hosts with a deleted hop](docs/migration.md#hosts-with-a-deleted-hop). Chains keep the order they were saved in, and a host created as disabled stays disabled.
- Save the usage coefficient when a node is created and accept 0 on update.
- Parallel subscription requests on SQLite no longer run out of database connections. The daily usage of a subscription link works on SQLite.
- Expiry warnings are neither skipped nor repeated when the check runs late or early, and notifications carry the time they were created. Remaining days in Telegram messages are counted in UTC.
- Regular admins get 403 instead of an error for users without an owner. A user's services no longer show services or users the admin cannot access.
- Admin tokens in URLs are masked in the web server logs.
- New MySQL and MariaDB installations use random passwords and a separate database account for the panel. The installer takes its Compose files and the sample Xray config from this repository. `docker-compose.yml`, `.env` and new data directories are readable by root only, and a new SQLite database only by the panel's user.
- **Action needed on older MySQL and MariaDB installations:** older installers used a fixed database password. The panel log and, from the second run on, `marzneshin update` warn about it. Follow [database passwords](docs/migration.md#database-passwords). The password is never changed automatically.
- The sample Xray config also applies its private address rule to domain names and blocks `localhost` names. Existing configs are not changed, not even by a repeated install. Review yours with [private destinations in Xray](docs/migration.md#private-destinations-in-xray).
- `marzneshin update` identifies the publishing repository by its permanent GitHub number. Installations from another fork must confirm it once. Run `sudo marzneshin update` twice for this version: the first run installs the new command, and the second one also restricts access to existing SQLite files. See [installed files and passwords](docs/migration.md#installed-files-and-passwords).
- Optional: `sudo marzneshin node-tls` turns on mutual TLS between the panel and the node on the same host. The default connection stays as it was. See [mutual TLS for the local node](docs/migration.md#mutual-tls-for-the-local-node).
- Background jobs process every user separately. A user that cannot be processed is logged by id and no longer stops expiry, quota, reset, notification or traffic jobs for others. A notification that fails no longer affects traffic accounting.
- New and changed users accept a `usage_duration` from 1 second to 100 years and a `data_limit` up to 2^50 bytes (1 PiB). `0` still means unlimited. An edit that would leave a user without a valid expiry gets 422 and changes nothing. Stored users outside these limits still load and can be corrected. See [user limits](docs/migration.md#user-limits).
- Edits to a user reach every node the user was or is assigned to, also while the user or its owner is suspended. Requests for a user that was removed in the meantime get 404 and leave it removed.
- A request that is refused releases its database locks at once, so parallel requests for the same user or admin get their answer without waiting.
- Disabling or deleting a node tells it to drop all its users first. So does moving a node to another address or port, for the old server. If the server does not answer within five seconds, the panel shows a warning with its address, and Marznode must be stopped there.
- An admin who still has users can no longer be deleted (409 in the API, an error in the CLI). Transfer or remove the users first.
- Turning off **Modify users access** for an admin now also blocks creating users.
- When an admin edits a user, services that were withdrawn from that admin are removed from the user. Edits by sudo admins keep them.
- A sudo admin can no longer be saved as disabled, because the switch never applied to sudo accounts. Accounts already stored that way keep working and can be edited.
- The panel remembers the TLS certificate of each `grpclib` node from the first connection on. If a node later shows another one, the panel sends it nothing until a sudo admin accepts the new certificate under **Nodes → Info**. This does not apply with `NODE_TLS_CA_FILE`. Revision `8e4b7d1c3a52` adds the columns. See [node certificates](docs/migration.md#node-certificates).
- New nodes can use the unencrypted `grpcio` connection only on the panel's own host. Existing nodes keep working and the panel logs a warning for them.
- Traffic reported by a node counts only for users it serves or served in the last day. Impossible amounts are ignored and logged.
- A `grpclib` node gets the full user list again after every reconnect. Before, a user disabled during a short connection loss could keep access until the next change on that node.
- Restarting a backend no longer lets an older update overwrite the new user list, and changes made while a node is offline no longer wait in memory. The node gets the full list when it returns.
- **Everyone logs in once more after this update.** Admin sessions are now tied to the stored password and end when it changes in any way, including a database restore. API integrations with a stored token need a new one, also with `JWT_ACCESS_TOKEN_EXPIRE_MINUTES=0`. See [login limit and sessions](docs/migration.md#login-limit-and-password-length).
- An open node log closes within a few seconds when the admin's session ends or loses sudo access.
- Admin login also answers 429 after 100 failed attempts from one client for any usernames, and blocked usernames stay blocked for the full five minutes. Private and carrier-grade NAT addresses and Unix sockets are exempt from this second limit.
- Requests over 8 MiB, and login requests over 64 KiB, get 413 while they arrive.
- Requests of an admin whose account was just deleted get 401. See [admins, users and nodes](docs/migration.md#access-rules-for-admins-and-nodes) for all changes to access rules.
- Subscription links of disabled, expired or limited users no longer contain hosts when **Placeholder if disabled** is off. The dashboard preview and the CLI export still show them.
- The bundled Xray subscription template opens its local SOCKS and HTTP ports on the user's own device only.
- The panel logs a warning when it listens on the network without TLS. See [panel address and TLS](docs/migration.md#panel-address-and-tls).
- `/openapi.json` is served only with `DOCS=true`. Subscription keys are masked in the web server logs.
- Webhooks no longer follow redirects, so enter the final address. Telegram messages are sent again once after the delay Telegram asks for, and send errors no longer show the bot token or proxy password.
- The expiry filter works in UTC whatever the time zone of the database server is.
- New panels start without a support link. Revision `c71f0a9d5e28` also clears it on panels that still have the original `t.me/support`.
- Removed endpoints that had no effect: `GET` and `PUT /api/system/settings/telegram` and `POST /api/nodes/{id}/resync`. Telegram is configured in `.env`.
- Removed settings that had no effect: `RECURRENT_NOTIFICATIONS_TIMEOUT`, `NUMBER_OF_RECURRENT_NOTIFICATIONS` and `DISABLE_RECORDING_NODE_USAGE`. Leftover lines in `.env` are ignored.
- Removed the last WireGuard credential code and the PyNaCl dependency.

# v0.8.2

## Highlights

- Migrate supported upstream SQLite installations to v0.8.1 with the [one-command launcher](docs/migration.md#direct-upgrade-to-v082). Verify that switch before upgrading to v0.8.2.
- Panel containers now use Python 3.14 on Alpine with musl. Replace shell-based health checks and rebuild native extensions before deploying.
- Set traffic budgets, user limits and expiration for individual admins. Existing admins start unlimited.
- Review inactive users before manual removal and protect accounts from cleanup. No scheduled deletion runs.
- Recover saved traffic samples after database errors and resynchronize nodes after failed restarts.
- Regular admins see only their own users in service responses. Cross-owner integrations need sudo access.
- The dashboard blocks iframe embedding. Check reverse proxies and custom integrations before upgrading.

## Upgrade and rollback

Read the [upgrade guide](docs/migration.md#v082-upgrade) before changing the panel image. Back up the database, deployment files and persistent storage. Keep the existing Marznode image. Stop other panel writers before starting v0.8.2.

Startup upgrades v0.8.1 databases from `57eba0a293f2` to `61b7ca2de5f4`. Installations already at that revision can keep their database. Verify login, traffic counters, node synchronization and subscription links.

To return to v0.8.1, stop the panel, back up current data, drain pending traffic and downgrade with the v0.8.2 image using the [rollback instructions](docs/migration.md#database-revisions). Downgrade removes quota and cleanup metadata. It cannot restore deleted users.

# v0.8.1

## Highlights

- Compare admin traffic and user counts in Statistics. Regular admins see their own users. Sudo admins can compare owners and view node rankings. Charts reuse existing hourly records.
- Use the dark dashboard and subscription page with locally served assets, Persian right-to-left layouts and a left-to-right Xray editor.
- Home now reads six counters in one query. Traffic recording uses set lookups and batches threshold checks. Tables keep rows visible during refreshes.
- PostgreSQL bulk user inserts now use the enum name already present in the database.

## Upgrade and rollback

Read the [migration guide](docs/migration.md) before changing an existing installation. Keep your database, configuration, node image and a local copy of the previous panel image. No schema migration from v0.8.0 is required. The Alembic head stays at `57eba0a293f2`.

The sample Compose files require `MARZNODE_IMAGE`. Set `MARZNESHIN_IMAGE` to the versioned panel image for the production sample. Existing literal image references do not require new environment variables.

## Docker images

The registry path is `ghcr.io/owner/repository-panel:v0.8.1`, using the lowercase GitHub owner and repository name. This package is separate from previous builds. For offline installation, download `SHA256SUMS` and the matching Linux image from this release. Use `amd64` for x86-64 or `arm64` for 64-bit ARM. In a directory containing those two files, run the following for AMD64, substituting `arm64` where applicable.

```sh
sha256sum --check --ignore-missing SHA256SUMS &&
sudo docker load -i marzneshin-linux-amd64.tar.gz
```

Use the loaded image name in Compose and start the panel with `--pull never` when using the offline archive.
