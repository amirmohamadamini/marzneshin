# Marzneshin

This project is a modified distribution of [Marzneshin](https://github.com/marzneshin/marzneshin), based on [upstream revision d3b25e2](https://github.com/marzneshin/marzneshin/commit/d3b25e23c4977c63eacc6aca591e0cdf0c2bcd68). Changes in v0.8.1 include the Statistics page, dashboard navigation, subscription templates and traffic accounting optimizations.

**v0.8.1** includes per-admin traffic comparisons, English and Persian statistics views and a dark dashboard. See [the release notes](CHANGELOG.md) for highlights and installation options.

**Moving from upstream Marzneshin?** Follow the [migration and rollback guide](docs/migration.md) before changing your panel image.

**Contributing?** Read the [development guide](docs/development.md) for setup, tests and documentation review.

## Table of Contents

- [Overview](#overview)
  - [Docs](#docs)
  - [Migrate from upstream](docs/migration.md)
  - [Features](#features)
  - [Supported Languages](#supported-languages)
- [Marznode](#marznode)
- [License](#license)
- [Contributors](#contributors)

# Overview

Marzneshin is a censorship circumvention tool utilizing other censorship circumvention tools.

Marzneshin controls the [Marznodes](https://github.com/marzneshin/marznode)
connected to it; monitoring/disabling/enabling users on marznode instances while
marznode manages and interacts with vpn backends (such as xray).

### Docs

For both Compose samples, set `MARZNODE_IMAGE` to your trusted Marznode image, including a tag or digest. For an existing installation, use the image already configured under `services.marznode.image`.

For the [sample Compose file](docker-compose.yml), set `MARZNESHIN_IMAGE` to the full panel image reference in your local Compose environment. For example, replace `owner/repository` in `ghcr.io/owner/repository-panel:v0.8.1` with the lowercase path of the repository publishing the image. Existing deployments with an explicit image can keep their Compose file.

For stable releases, you can also use the [Docker Hub mirror](https://hub.docker.com/r/amiramini/marzneshin). Verify the digest against the GitHub release before switching. Nightly images stay on GHCR.

```sh
docker pull amiramini/marzneshin:v0.8.1
```

When running a standalone copy of `script.sh`, set `MARZNESHIN_REPO` to the publishing GitHub repository (`OWNER/REPOSITORY`) in the installer environment. A Git checkout can use its GitHub origin. For private repositories, authenticate Docker to GHCR first. Provide `GITHUB_TOKEN` through the environment for private script downloads and self-updates. Keep credentials out of commands and version control.

See the [upstream documentation](https://docs.marzneshin.org) for general usage. For this fork, check the release notes under **Releases** in this repository for compatibility changes.

### Features

- **Web UI** Dashboard
- **Multi Nodes** support for traffic distribution, scalability, and fault tolerance
- Supports protocols **Vmess**, **VLESS**, **Trojan** and **Shadowsocks** as provided by xray
- **Multi-protocol** for a single user
- Manage users' access to inbounds separately using **services**
- **Multi-user** on a single inbound
- Limit users' data and set exire dates
- Reset traffic periodically (daily, weekly,...)
- **Subscription link** compatible with **V2ray** (e.g. V2RayNG, OneClick, Nekoray, etc.), **Clash** and **ClashMeta**
- Automated **Share link** and **QRcode** generator
- System, nodes, traffic statistics, users monitoring
- Integrated **Command Line Interface (CLI)**
- [**Multi-admin** support](https://github.com/marzneshin/marzneshin/issues/73) (WIP)
- Marzneshin is decoupled from VPN backends
- Resilient and fault tolerant node management

**Deployment and Developer Kit:**

- REST-full API
- Kubernetes and multiple deployment strategy and options (WIP)

### Supported Languages

- Russian (WIP)
- English
- Kurdish (Soranî, Kurmancî)
- Persian
- Arabic
- Simplified Chinese

# marznode

[marznode](https://github.com/marzneshin/marznode) is the backend needed to run proxy servers.

# License

Published under [AGPL-3.0](./LICENSE).

# Contributors

Credit goes to the [upstream contributors](https://github.com/marzneshin/marzneshin/graphs/contributors) and the maintainers of this distribution. See the [development guide](docs/development.md) before submitting changes.
