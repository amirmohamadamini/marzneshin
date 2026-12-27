# Development guide

## Password compatibility

The panel and CLI share the admin models in `app/models/admin.py`. Use the pinned bcrypt package directly. Keep the existing UTF-8 byte handling and bcrypt 2b cost 12 output compatible with prior panels. Run `pytest tests/test_passwords.py` and check both upgrade and rollback with synthetic accounts before changing the hash format or dependencies.

## Run locally

Use Python 3.15.3 or a later 3.15 patch to match source CI. From the repository root, create and activate a virtual environment and install the dependencies.

```sh
python -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m pip install black==26.12.0 pylint==4.2.1 pytest pytest-alembic
[ -f .env ] || cp .env.example .env
```

In PowerShell, activate with `./.venv/Scripts/Activate.ps1` and copy the environment file with `if (!(Test-Path .env)) { Copy-Item .env.example .env }`.

Set `DEBUG=true` in `.env` when running the API with Vite. Without a database override, local development uses SQLite at `db.sqlite3`.

```sh
alembic upgrade head
python main.py
```

The API defaults to port 8000. Set `DOCS=true` to enable `/docs`. Run `python marzneshin-cli.py --help` for administrator setup and other CLI commands.

Use Node.js 24 and pnpm 9 for the dashboard. From `dashboard/`, run the following in a second terminal.

```sh
pnpm install --frozen-lockfile
VITE_BASE_API=http://localhost:8000/api/ pnpm dev
```

In PowerShell, set `$env:VITE_BASE_API = 'http://localhost:8000/api/'` before running `pnpm dev`. If Vite cannot resolve the Git version, set `VITE_LATEST_APP_VERSION=dev` in the environment.

## Project layout and conventions

- `main.py` starts the FastAPI app in `app/marzneshin.py`. Routes are in `app/routes/`, API schemas in `app/models/`, and SQLAlchemy models, CRUD and Alembic revisions in `app/db/`. The Typer CLI lives in `marzneshin-cli.py` and `cli/`.
- Use `AdminDep` or `SudoAdminDep` for protected endpoints and preserve ownership and service-access checks for non-sudo admins. Subscription endpoints use `SubUserDep` for token validation.
- Define environment settings in `app/config/env.py` and document them in `.env.example`. For schema changes outside the rollback compatibility window, review a new Alembic revision, preserve released revisions and keep a single migration head across all supported engines. Edit `app/marznode/marznode.proto` before regenerating Python stubs and preserve Marznode protocol compatibility.
- The React dashboard uses TanStack Router file routes in `dashboard/src/routes/`. Entity queries and mutations belong in the module's `api/` directory, shared UI lives in `src/common/components/`, and imports can use the `@marzneshin/*` alias. Regenerate `src/routeTree.gen.ts` through Vite. Use `t("...")` for user-visible text, add the English key to `dashboard/public/locales/en.json`, and run `bash tools/check_translations.sh` from the repository root. The dashboard bundles English as the fallback and versions other locale requests by content hash. Preserve the query string in proxy cache keys.
- Tailwind and React share `dashboard/screens.json`. Check tables in English and Persian at 320, 390 and 1440 px. Use zero-based page indexes inside the table and convert to one-based pages when building API requests. Verify keyboard activation, final-page controls, accessible names and horizontal scrolling.
- Statistics results stay fresh for 15 seconds and expire after 60 seconds without observers. Scope results by validated account, role, owner and range. Only the owner list may persist during a filter change. Test manual refresh and switching accounts in one tab.
- Validate the current admin in the dashboard route before loading children and reuse its role in sudo routes. Show placeholders on initial table loads and keep loaded rows visible when refreshing the same query. Clear them when changing owners or filters. The statistics API at `GET /api/system/stats/overview` enforces sudo-only admin comparisons, owner selection and node rankings. Reuse hourly `NodeUserUsage` records and return rankings in descending traffic order so the dashboard can scale its bars from the first row.
- When changing overview queries, compare 24-hour and 7-, 30- and 90-day responses for sudo, a selected owner and a regular admin. Check the MariaDB plan with realistic retention and owner sizes on an isolated database. Keep timestamp bounds indexable, apply owner restrictions before the ranking limit and preserve historical usage from removed users. Use the same fixture to compare results with the previous build.
- The database stores naive UTC. Convert incoming dates with `naive_utc` from `app/utils/system.py`, and take usage ranges from `StartDateDep` and `EndDateDep`, which also check them.
- After a change that affects many users, commit and call `marznode.operations.resync_nodes` once with the ids of the affected nodes. Use `update_user` only for a single user. When calls for one node overlap, the newest one decides whether the node is healthy.
- Routes that change one stored user call `crud.lock_user` first, through `_lock_user` in `app/routes/user.py`. It reads the row again under a lock and reports a user removed in the meantime. Do not await between that call and the commit. Take the row of the signed-in admin from `get_db_admin`, which answers 401 when the account is gone.
- `User` and `UserResponse` in `app/models/user.py` also load stored rows, so they only normalize values. Checks that can refuse a value belong to `UserCreate`. Background jobs wrap each record in `isolated` from `app/tasks/isolation.py`, so that one failure does not stop the job, and commit inside it. Cover new jobs in `tests/test_background_jobs.py`.
- Before deleting hosts, or inbounds and nodes that own them, call `crud.unchain_hosts`. It leaves a null step in other hosts' chains, and subscriptions skip those hosts. `chain_ids` does not show that step, so saving the same ids leaves the chain as it is and only `null` always clears it. SQLite does not enforce foreign keys here, so also remove link rows explicitly.
- The installer `script.sh` downloads the files in `deploy/` and `.env.example` from `master`, so keep them compatible with the published script. Database templates must work with `tools/migration_server.py`, which reads the credentials from the service environment.
- Keep secrets out of the repository, including local environment files, databases, private keys and tokens.

## Verify changes

Before committing or merging, use the diff against the target branch to identify which checks apply. Record the checks that ran and their results, failure details and the reason for any skipped check.

For backend changes in `app/`, `cli/`, `tests/` or `alembic.ini`, run the format, import and test checks from the repository root. Set `SQLALCHEMY_DATABASE_URL` to a disposable database before running migration tests. Format changed Python files with the pinned Black version and review the diff.

```sh
python -m black --check app
pylint --errors-only app cli
python -c "import app.marzneshin"
python -m pytest tests -q
```

The backend CI matrix exercises migrations on SQLite, PostgreSQL, MySQL and MariaDB. The suite also covers notifications, subscription rendering and statistics access and time windows. [Backend test matrix](../.github/workflows/migration.yml) · [API lint](../.github/workflows/api-ci.yml)

CI runs the backend tests in parallel by file with pytest-xdist (`python -m pytest tests -n auto --dist loadfile`), so keep each test file independent of the others. Workflows skip unrelated changes: backend tests ignore dashboard and documentation changes, and the dashboard, lint, JSON and translation checks run only when their files change. The required documentation, privacy and security checks run on every pull request. A new push to a pull request cancels its previous runs.

Pylint must report no errors. Silence a false alarm on its own line with the message name. `pyproject.toml` skips only the generated Marznode files.

For dashboard changes, run the following in `dashboard/`. The lint check requires zero warnings, and the build includes TypeScript checking.

```sh
export VITE_BASE_API=/api/
pnpm lint
pnpm build --base /dashboard/
pnpm test --run
```

In PowerShell, set `$env:VITE_BASE_API = '/api/'` before these commands. [Dashboard CI](../.github/workflows/dashboard-ci.yml)

## Release and rollback

Keep v0.8.1 interchangeable with v0.8.0 on the same database at Alembic head `57eba0a293f2`. Preserve the schema, indexes, stored values, API contracts, Marznode protocol and required configuration. Defer incompatible changes to a separately documented release.

For traffic changes, test new and returning users, usage coefficients, threshold crossings and disabled notifications. Verify Home counters in both sudo and owner scope. Before release, run the candidate against a populated v0.8.0 test database. Switch back to v0.8.0 and verify it can read and increment traffic written by the candidate.

The [automated migration](migration.md#direct-upgrade-to-v082) targets the published stable image. Keep the target digest, database schema checks and rollback compatibility aligned with that release. Test upgrades only on disposable Compose projects in an isolated Docker host. A simulated Docker run cannot verify image startup, traffic recording or live node synchronization.

For deployment, follow the project documentation linked from the README and use the migration guide for the panel switch and rollback. [Project README](../README.md#docs) · [Migration guide](migration.md)

## Documentation review

Review `docs/development.md` and `docs/migration.md` for every change and before each release. Update either guide in the same PR when the change affects its contents. Record operator-facing upgrade steps, compatibility changes and rollback details in the migration guide when applicable. For releases, verify the image reference, upstream baseline, Alembic head and rollback instructions against the target revision. Record breaking changes that affect users upgrading from older versions.

Before merging, require the [documentation review check](../.github/workflows/docs-review.yml) to pass on the latest revision and PR description. For each flagged guide, update it or add a separate line to the PR description beginning with `docs/development.md unchanged:` or `docs/migration.md unchanged:`, followed by a specific reason of at least three words. Editing the PR description reruns the check. Review the reasons for accuracy, restore missing or empty guides, and keep the [path rules](../tools/check_docs.py) current when files move or deployment paths change.

## Optional pull request notifications

Configure the repository secrets `TELEGRAM_BOT_TOKEN` and `TELEGRAM_CHAT_ID` to send pull request numbers and links. Set `TELEGRAM_THREAD_ID` only for a topic. Without the two required secrets, the notification step is skipped.

## CLI verification

Run `python -m pytest tests/test_cli*.py tests/test_management_cli.py tests/test_migration_workflow.py` against disposable data. Verify the packaged panel command in the non-root smoke check. The SQLite hosted migration fixture checks management file replacement and offline restoration. The host command tests stub Docker and network calls, including update and uninstall. Never exercise uninstall on a real host.

## Release builds

For v0.8.2, verify that the panel and dashboard versions match and that Alembic has one head at `61b7ca2de5f4`. Test upgrades from v0.8.1 and the [drain and downgrade procedure](migration.md#database-revisions) using disposable data.

The [Package workflow](../.github/workflows/package.yml) builds the panel for Linux AMD64 and ARM64. Stable tags (`vX.Y.Z`) publish the version and `latest` to `ghcr.io/owner/repository-panel` using the lowercase repository path. The workflow mirrors the same image index to `docker.io/username/marzneshin` under both tags. Scheduled and manual nightly builds publish `nightly` to GHCR only. The dashboard is built in its own job without write access, and stable images are built without a layer cache.

Before tagging, create the public `marzneshin` repository on Docker Hub. Set the GitHub Actions repository secrets `DOCKERHUB_USERNAME` to the Docker Hub account name and `DOCKERHUB_TOKEN` to a token with read and write access. Verify both registries report the same index digest and both platforms. Include the full immutable GHCR reference in the release notes. Check both Docker archives and the checksums in the short-lived `release-images` artifact before attaching them to the release.

To mirror a published stable release without rebuilding, run [Mirror stable image](../.github/workflows/mirror.yml) on `master`. Set `version` to the release tag (for example, `v0.8.1`) and `digest` to the complete `sha256:…` index digest recorded in the GitHub release notes. Leave `latest` off unless promoting the current latest stable release.

## Node recovery and traffic recording

Run `python -m pytest tests/test_node_recovery.py tests/test_node_tls.py tests/test_node_certificate.py tests/test_record_usages.py` in an isolated test environment. Keep snapshot recovery independent of transport state changes, allow only one update stream per node and propagate cancellation. `NodeChannel` compares the node's certificate on every connection, before any request, so open connections only through it. `accepts_updates` tells whether a single update can still reach a node. Every other change is part of the next full list, which drops the updates queued before it. Never log raw RPC payloads or credentials.

On Windows, start the panel through `python main.py` to use the selector event loop. The default Windows proactor loop can hang at interpreter shutdown with an active `grpcio` stream. Test both recovery and process exit. Failed or cancelled restarts trigger a fresh snapshot without replaying the restart request.

### Traffic recovery

Alembic revision `bc728ddc061e` adds `pending_usage`. The recorder drains pending samples before polling again. Each poll uses one UTC cutoff for quota resets and hourly buckets. A failed initial save on one node is reported after the other saved samples are applied. It saves each nonempty reply with a unique token, timestamp, raw total and already weighted per-user deltas. One active recorder per database is required. The conditional delete and all counter increments share one transaction. If a commit response is lost, the next cycle reads the database to determine what remains. Threshold notifications run after commit and can still be missed on a crash.

Before saving a reply, the recorder drops amounts above `MAX_USER_SAMPLE` and users that the node does not serve and did not serve in the last day. Node totals keep the traffic of such users. After an integrity or stale-row failure, the recorder retries by node and checks which users still exist. Node totals retain raw traffic for deleted users. Only existing accounts receive usage and hourly rows. Samples older than the last quota reset count toward lifetime traffic and history only. If the node was deleted, existing users still receive their counters without creating orphan node rows. The node protocol has no acknowledgement of panel persistence. A crash or database outage before the initial save can still lose a reply. Test first-save failures, application failures, lost replies and guarded downgrade before release.

### Slow queries

Set `SQLALCHEMY_SLOW_QUERY_MS` to a positive integer such as `250` and restart to log completed database cursor operations at or above that duration. Zero disables the hooks. The warning contains dialect, statement category, elapsed time and application call site where available. It excludes SQL and parameter values. It measures cursor execution only, excluding connection checkout, result processing and response serialization.

### Compatibility workflow

`.github/workflows/marzgo.yml` runs the real node and Xray integration suite for relevant pull requests and master pushes. Weekly and manual runs also test the pinned v0.8.1 panel. Update the reviewed Marzgo v0.1.2 commit, legacy fixture revision, Xray server and client checksums together when changing versions. Run the workflow manually to verify both panel versions. The stable node pin currently matches the reviewed development revision. It does not follow future branch changes automatically.

## Privacy review

Before pushing, run `python3 -I tools/check_privacy.py origin/master HEAD` from a full clone. Use a project role or GitHub noreply address for commits. Review the display name separately. The check cannot recognize every personal name or secret. GitHub receives commits before CI runs, so a failed scan cannot undo a public disclosure.

The required **Review pull request privacy** check inspects the title, description, source branch, raw commit metadata, paths and changed file versions in every proposed commit. Removing a sensitive file in a later commit does not clear a finding. Rework the affected commits before resubmitting. Rotate any credentials that were exposed. Keep real addresses, local home paths, phone numbers, private configuration, credentials and links to private assistant sessions, chats or project threads out of submissions. Naming the tool that helped in a footer is fine, as long as it names no person, account or email: a footer or trailer that also names a person (including a human co-author trailer), a line saying who requested the work, or an attribution comment with a GitHub login fails. The link and attribution rules are heuristics, documented at the top of `tools/check_privacy.py`: generic chat paths count only with opaque ids, and a footer that names no tool is not treated as attribution, so review those by hand. The scanner rejects binary, non-UTF-8 and over-5-MiB files it cannot review. Keep necessary third-party license notices intact. Only in `dashboard/pnpm-lock.yaml`, the email check recognizes numeric package versions and numbered prereleases while still checking contact addresses.

The Actions secret `PRIVACY_TOKEN_HASHES` contains whitespace-separated SHA-256 digests of lowercase restricted tokens (ASCII letters and digits, at least four characters, optionally ending in `.md`). The workflow requires it for pull requests from this repository. Forks get no secrets, so their pull requests are checked with the general rules only: review those for restricted words by hand. Earlier versions used a repository variable with this name, which GitHub prints in public logs. Create the secret with the same value under **Settings → Secrets and variables → Actions**, then delete the variable. GitHub does not show a secret again, so keep your own copy and export it locally as `PRIVACY_TOKEN_HASHES`. Use newline-separated `PRIVACY_TERMS` locally for additional literal matches. Generic AI tool and model names are always allowed, even if their digest is listed: `ALLOWED_TOKEN_HASHES` in `tools/check_privacy.py` holds their digests, and only the exact word is exempt. Never put private values in repository variables. The check reports categories and commit IDs without reproducing matched text.

## Vendored scripts

The default subscription page inlines QRCode.js. Preserve the full [upstream MIT notice](https://github.com/davidshimjs/qrcodejs/blob/04f46c6a0708418cb7b96fc563eacae0fbf77674/LICENSE) in its script comment. Verify the upstream file and rendered page when updating the library.

## Admin quotas

A sudo admin can edit quotas under **Admins → choose an admin → Quota**. Sudo accounts are exempt. Regular admins can see their own quota on Home and Statistics. Use `GET /api/admins/{username}/quota` to read it. Only sudo admins can use `PUT` on that route or `POST` to its `/reset` subpath. Traffic values in the API are bytes.

- Actual mode charges measured usage. User allowances can add up to more than the admin limit.
- Allocated mode also reserves the unused portion of each remaining user's allowance. Set finite user and admin traffic limits first. Adding a user, transferring ownership or resetting user usage must fit the budget. Removing a user frees unused allowance. Traffic already spent stays charged to the original owner.
- Disabled and expired users still count toward the user cap. Removed users do not. Full capacity prevents additional assignments while existing users can spend their allowance.
- Reaching the measured traffic limit or passing the expiration date suspends user access. Admin login and individual settings are preserved. Raising limits, extending expiration or resetting usage restores only eligible users. Enforcement follows traffic polling and periodic review, so some overrun is possible.
- A manual reset clears the admin usage counter. Optional monthly resets run at the start of each UTC month. Neither resets individual user counters or removes reservations. The recorder associates samples with the owner at first save. Replay respects the reset boundary.
- The default traffic warning is 80% including reservations. Configure a notification channel for delivery. The warning can fire again after usage drops below the threshold.

See [migration and rollback](migration.md#development-builds-after-v081) before changing versions.

## Manual user cleanup

Sudo admins can preview and remove users from **Settings → Cleanup**. Select a status and a duration of 1–120 calendar months in UTC, optionally restricting by owner or service. The default is disabled for over six months. Disabled and traffic-limited dates track continuous status since an observed transition. Expiration uses the fixed expiration date. Accounts paused by admin quotas, protected users and accounts configured for automatic traffic resets are excluded. Individual deletion remains separate.

Use **All statuses** with one specific admin to include active accounts. Leave the service filter empty to match every eligible user of that admin. Export the preview for review. The CSV is not a restorable backup.

- `POST /api/cleanup/preview` accepts `status`, `months`, `admin_id` and `service_id`. For `all`, set `months` to null and provide the owner ID. The response includes up to 2,000 eligible users ordered by ID and a signed preview valid for five minutes.
- `POST /api/cleanup/execute` accepts the same `filters`, the preview `token`, 1–200 distinct selected `ids` and `confirm_count`. The `all` filter also requires the exact owner username in `confirm_admin`. Refresh the preview after each batch or on HTTP 409. A changed selection aborts the whole batch.
- Removal clears usernames and marks accounts removed, then requests node removal. Existing traffic counters are retained. The operation has no panel undo. The response includes the number of nodes still awaiting synchronization in `pending_nodes`. Check connectivity before assuming access has been revoked on those nodes. No scheduled retention or history pruning is enabled.
- The legacy `DELETE /api/users/expired` endpoint keeps its existing permissions, owner scope and seconds-based duration. It shares the exclusions, transactional checks and node removal logic. It does not use the interactive confirmation flow.

Run `CLEANUP_MARIADB_TESTS=1 python -m pytest tests/test_cleanup_concurrency.py` with Docker and PyMySQL to exercise races on a temporary MariaDB instance. This test provisions its own database.

## Subscription templates

Admins edit Xray, sing-box and Clash templates under Settings, and per-host choices in the host dialog. `app/utils/subscription_templates.py` resolves each format in this order: the template of the matched User-Agent rule, the host's own Xray template, the panel default, the `.env` file, then the bundled file. Templates are parsed as JSON or YAML data and never rendered with Jinja. Xray hosts pick a whole template, because each host gets its own Xray config. sing-box and Clash return one document for all hosts, so a host gets a JSON override merged into its own outbound. Keys that carry credentials or that selectors reference cannot be overridden. A User-Agent rule can also set `min_version`, which `rule_matches` in `app/routes/subscription.py` compares with the version of the app its pattern names, and `xray_format`. With `flat`, `flatten_outbound` moves each generated server from `settings.vnext` or `settings.servers` directly into `settings`, as Xray requires after 26.11.9. Xray before 25.10.15 cannot read that form, so `classic` stays the default. All template routes are sudo-only. Extend `tests/test_subscription_templates.py` when changing lint rules, lookup order or overrides. The preview (`POST /api/subscription-templates/preview`) uses `resolve_client`, `subscription_headers`, `render_subscription` and `config_mimetype` from `app/routes/subscription.py`, so it picks the same client, headers, media type and status as the live link. With client `auto`, its `accept` field plays the Accept header: with `template_on_acceptance` on, `text/html` gets the HTML page before any rule. A blocked client shows status 404 and no match shows the JSON `null` the link returns. The preview never records a subscription update and never shuffles, so its order is stable and a note says when the live link shuffles. Its `profile-web-page-url` header is the user's subscription URL rather than the request URL. The parity tests in that file compare both routes. Setting a default locks the settings row before the template is read, so concurrent changes leave exactly one default per format. `tests/test_template_defaults.py` also runs against a real database when `TEMPLATES_TEST_DATABASE_URL` is set (CI sets it in the PostgreSQL, MySQL and MariaDB jobs). It upgrades that database and deletes every template in it, so never point it at a panel database.

## Outbound proxies

`app/utils/proxy.py` validates and masks proxy URLs for both the Telegram notifier and node connections. Accept only schemes that `python-socks` can open (`socks5`, `socks4`, `http`). Never log or return a proxy password. Use `mask_proxy_url` for display and `scrub` for error text.

Node proxies are supported only on `grpclib`. `ProxiedChannel` in `app/marznode/grpclib.py` opens a socket through the proxy and starts TLS on it with the node's host name, so certificate checks behave as on a direct connection. Run `python -m pytest tests/test_proxy.py tests/test_node_proxy.py` after changing either path. The node test drives a real SOCKS5 hop with mutual TLS.

## Security checks

Pin every action in `.github/workflows` to a full commit SHA with its version in a comment. Look the SHA up in the official repository, for example with `git ls-remote --tags https://github.com/actions/checkout`, and use the line ending in `^{}` if there is one. `tests/test_workflows.py` checks this.

The Security checks workflow runs on pull requests to master, pushes to master and weekly. CodeQL analyzes Python and JavaScript/TypeScript separately. Both jobs use advanced setup without a repository variable. Forks must support code scanning. Review analysis results under Security before approving changes.

Grype checks repository manifests and locally built Linux AMD64 and ARM64 images on native runners. These jobs do not publish images or receive registry credentials. Failed scans, missing reports and failed non-root startup checks fail CI. Require the dependency check and both container checks on master alongside the documentation and privacy checks. Enable Dependabot alerts for ongoing monitoring. Low through critical and unclassified matches block merging. Negligible matches remain visible. Reports are retained for seven days even on policy failures.

Both Grype jobs restore the installed advisory database from a cache keyed by the UTC date and still let Grype check for a newer build before scanning. `tools/advisory_summary.py` accepts five reviewed FTS5 findings for the exact image package `sqlite-libs` 3.55.0-r0, because the panel uses no FTS5 and no SQLite release has the fixes yet. Any other version or advisory still fails. Remove that exception when the Dockerfile moves to a fixed SQLite.

For Alpine `python3` build `3.14.11-r0`, CI verifies three fixes by SHA-256 inside the built image. The [POP3 fix](https://github.com/python/cpython/commit/b234a2b67539f787e191d2ef19a7cbdce32874e7) for CVE-2025-15367 is backported using the checksum-pinned CPython 3.15.3 module. The [CPython 3.14 HTTP parser](https://github.com/python/cpython/commit/03cc8bb1ea4d62d069124cebba437e2c7145021c) includes the CVE-2026-103995 fix and rejects conflicting Content-Length values (CVE-2026-147483). Other package versions or changed files require fresh review. Retire the POP3 overlay once Alpine ships the fix.

The panel images use Alpine 3.25’s Python 3.14 with musl. The runtime has no shell or package manager. Both architectures use signed `sqlite-libs` 3.55.0-r0 from Alpine edge. Return to the stable repository once both architectures provide the fix for CVE-2026-119586 (3.54.1-r1 or later). Use musllinux wheels for native extensions. Check that native runtime dependencies have compatible wheels for both architectures before changing the pins. Use Node 24, pnpm 9 and the committed dashboard lockfile together. Older development tools still call glob with callbacks. Keep the compatibility adapter in `dashboard/tools/glob-compat` until those consumers are upgraded. The formatter skips six historical migration files to keep their released contents intact.

To reproduce the non-root startup test with Docker Compose on a local Docker socket, build the dashboard, then run:

```sh
docker build -t panel-check:local .
python3 tools/smoke_nonroot.py --packaged panel-check:local
```

The test creates a temporary Compose project with networking disabled, a read-only root filesystem and disposable SQLite storage. It checks startup migrations, database writes and dashboard access. Omitting `--packaged` overlays a copy of the current application and dashboard on the local image's runtime dependencies. No deployment environment file is used.

Run the API permission matrix in `tests/test_access_controls.py` when changing role checks. Extend the CLI, notification and custom subscription template tests when adding new behaviors. Never use live notification credentials in tests.
