#!/usr/bin/env bash
set -e

APP_NAME="marzneshin"
NODE_NAME="marznode"
CONFIG_DIR="/etc/opt/$APP_NAME"
DATA_DIR="/var/lib/$APP_NAME"
NODE_DATA_DIR="/var/lib/$NODE_NAME"
COMPOSE_FILE="$CONFIG_DIR/docker-compose.yml"
# GitHub's permanent number of the publishing repository. A name can be
# renamed and then registered by somebody else, the number cannot.
PUBLISHER_ID=1493312758

colorized_echo() {
    local color=$1
    local text=$2

    case $color in
        "red")
        printf "\e[91m${text}\e[0m\n";;
        "green")
        printf "\e[92m${text}\e[0m\n";;
        "yellow")
        printf "\e[93m${text}\e[0m\n";;
        "blue")
        printf "\e[94m${text}\e[0m\n";;
        "magenta")
        printf "\e[95m${text}\e[0m\n";;
        "cyan")
        printf "\e[96m${text}\e[0m\n";;
        *)
            echo "${text}"
        ;;
    esac
}

check_running_as_root() {
    if [ "$(id -u)" != "0" ]; then
        colorized_echo red "This command must be run as root."
        exit 1
    fi
}

detect_os() {
    # Detect the operating system. /etc/os-release exists on every
    # supported distro (Debian 13, Ubuntu 26.04 and older); lsb_release is
    # no longer installed by default, so it is only a last resort.
    OS_ID=""
    OS_ID_LIKE=""
    if [ -f /etc/os-release ]; then
        OS=$(. /etc/os-release && echo "$NAME")
        OS_ID=$(. /etc/os-release && echo "$ID")
        OS_ID_LIKE=$(. /etc/os-release && echo "${ID_LIKE:-}")
        OS_VERSION=$(. /etc/os-release && echo "${VERSION_ID:-}")
    elif command -v lsb_release >/dev/null 2>&1; then
        OS=$(lsb_release -si)
        OS_VERSION=$(lsb_release -sr)
    elif [ -f /etc/redhat-release ]; then
        OS=$(awk '{print $1}' /etc/redhat-release)
    elif [ -f /etc/arch-release ]; then
        OS="Arch"
    else
        colorized_echo red "Unsupported operating system"
        exit 1
    fi

    # Map the distro to a family so derivatives (Mint, Pop!_OS, Rocky...)
    # use the right package manager.
    case " $OS_ID $OS_ID_LIKE " in
        *" ubuntu "*|*" debian "*) OS_FAMILY="debian" ;;
        *" centos "*|*" rhel "*|*" almalinux "*|*" rocky "*) OS_FAMILY="rhel" ;;
        *" fedora "*) OS_FAMILY="fedora" ;;
        *" arch "*) OS_FAMILY="arch" ;;
        *)
            case "$OS" in
                Ubuntu*|Debian*) OS_FAMILY="debian" ;;
                Fedora*) OS_FAMILY="fedora" ;;
                CentOS*|AlmaLinux*|Rocky*) OS_FAMILY="rhel" ;;
                Arch*) OS_FAMILY="arch" ;;
                *)
                    colorized_echo red "Unsupported operating system: $OS"
                    exit 1
                ;;
            esac
        ;;
    esac
    colorized_echo blue "Detected OS: $OS ${OS_VERSION:-}"
}

detect_and_update_package_manager() {
    colorized_echo blue "Updating package manager"
    case "$OS_FAMILY" in
        debian)
            PKG_MANAGER="apt-get"
            export DEBIAN_FRONTEND=noninteractive
            $PKG_MANAGER update
        ;;
        rhel)
            if command -v dnf >/dev/null 2>&1; then
                PKG_MANAGER="dnf"
            else
                PKG_MANAGER="yum"
            fi
            $PKG_MANAGER makecache -y
            $PKG_MANAGER install -y epel-release || true
        ;;
        fedora)
            PKG_MANAGER="dnf"
            $PKG_MANAGER makecache -y
        ;;
        arch)
            PKG_MANAGER="pacman"
            $PKG_MANAGER -Sy
        ;;
        *)
            colorized_echo red "Unsupported operating system"
            exit 1
        ;;
    esac
}

detect_compose() {
    # Check if docker compose command exists
    if docker compose version >/dev/null 2>&1; then
        COMPOSE='docker compose'
    elif docker-compose version >/dev/null 2>&1; then
        COMPOSE='docker-compose'
    else
        colorized_echo red "docker compose not found"
        exit 1
    fi
}

install_package () {
    if [ -z "$PKG_MANAGER" ]; then
        detect_and_update_package_manager
    fi

    PACKAGE=$1
    colorized_echo blue "Installing $PACKAGE"
    case "$OS_FAMILY" in
        debian)
            DEBIAN_FRONTEND=noninteractive $PKG_MANAGER -y install "$PACKAGE"
        ;;
        rhel|fedora)
            $PKG_MANAGER install -y "$PACKAGE"
        ;;
        arch)
            $PKG_MANAGER -S --noconfirm "$PACKAGE"
        ;;
        *)
            colorized_echo red "Unsupported operating system"
            exit 1
        ;;
    esac
}

install_docker() {
    # Install Docker and Docker Compose using the official installation
    # script (supports Debian 13 "trixie" and Ubuntu 26.04 "resolute").
    colorized_echo blue "Installing Docker"
    local installer
    installer=$(mktemp)
    if ! curl -fsSL https://get.docker.com -o "$installer"; then
        rm -f "$installer"
        colorized_echo red "Failed to download the Docker install script"
        exit 1
    fi
    sh "$installer"
    rm -f "$installer"
    colorized_echo green "Docker installed successfully"
}

ensure_docker_running() {
    # Distro packages may leave the service disabled or stopped.
    if command -v systemctl >/dev/null 2>&1 && [ -d /run/systemd/system ]; then
        systemctl enable --now docker >/dev/null 2>&1 || true
    fi
    if ! docker info >/dev/null 2>&1; then
        colorized_echo red "Docker is installed but not running."
        colorized_echo red "Start it (systemctl start docker) and try again."
        exit 1
    fi
}

install_compose() {
    # Docker from the distro (docker.io) does not always ship compose.
    if docker compose version >/dev/null 2>&1 || \
        docker-compose version >/dev/null 2>&1; then
        return 0
    fi
    colorized_echo blue "docker compose not found, installing it"
    # docker-compose-plugin: Docker's own repo (get.docker.com)
    # docker-compose-v2: Ubuntu's repo; docker-compose: Debian/Fedora/Arch
    for pkg in docker-compose-plugin docker-compose-v2 docker-compose; do
        if install_package "$pkg" >/dev/null 2>&1; then
            if docker compose version >/dev/null 2>&1 || \
                docker-compose version >/dev/null 2>&1; then
                colorized_echo green "Installed $pkg"
                return 0
            fi
        fi
    done
    colorized_echo red "Could not install docker compose automatically."
    colorized_echo red "See https://docs.docker.com/compose/install/linux/"
    exit 1
}

repo_from_origin() {
    local script=${BASH_SOURCE[0]} checkout origin
    [ -f "$script" ] || return 1
    checkout=$(dirname -- "$script")
    git -C "$checkout" ls-files --error-unmatch -- "${script##*/}" >/dev/null 2>&1 || return 1
    origin=$(git -C "$checkout" config --local --get remote.origin.url) || return 1
    case "$origin" in
        https://github.com/*|ssh://git@github.com/*) origin=${origin#*github.com/} ;;
        git@github.com:*) origin=${origin#git@github.com:} ;;
        *) return 1 ;;
    esac
    origin=${origin%/}
    printf '%s\n' "${origin%.git}"
}

panel_image() {
    sed -nE "/^  marzneshin:/,/^  [^[:space:]]/s#^[[:space:]]+image:[[:space:]]+['\"]?([^[:space:]'\"]+).*#\1#p" "$1"
}

repo_from_installed_image() {
    # Installations made before the repository was saved have a literal GHCR image.
    local image
    [ -r "$COMPOSE_FILE" ] || return 1
    image=$(panel_image "$COMPOSE_FILE") || return 1
    [[ "$image" == ghcr.io/* ]] || return 1
    image=${image#ghcr.io/}
    image=${image%%[:@]*}
    printf '%s\n' "${image%-panel}"
}

resolve_repo() {
    FETCH_REPO=${MARZNESHIN_REPO:-}
    if [ -z "$FETCH_REPO" ] && [ -r "$CONFIG_DIR/repository" ]; then
        FETCH_REPO=$(cat -- "$CONFIG_DIR/repository")
    fi
    if [ -z "$FETCH_REPO" ]; then
        FETCH_REPO=$(repo_from_installed_image) || true
    fi
    if [ -z "$FETCH_REPO" ]; then
        FETCH_REPO=$(repo_from_origin) || true
    fi
    [[ "$FETCH_REPO" =~ ^[A-Za-z0-9-]+/[A-Za-z0-9._-]+$ &&
        "${FETCH_REPO#*/}" != . && "${FETCH_REPO#*/}" != .. ]]
}

fetch_repo_file() {
    if [ -n "${GITHUB_TOKEN:-}" ]; then
        # Pass the header on stdin so the token stays out of the process list.
        printf 'header = "Authorization: token %s"\n' "$GITHUB_TOKEN" |
            curl -fsSL -K - "$@"
    else
        curl -fsSL "$@"
    fi
}

repo_lookup() {
    # Print "<id> <owner/name>" for a path of the GitHub API.
    local json
    json=$(fetch_repo_file "https://api.github.com/$1") || return 1
    if command -v jq >/dev/null 2>&1; then
        jq -r '"\(.id) \(.full_name)"' <<< "$json"
    else
        python3 -I -c 'import json, sys; r = json.load(sys.stdin); print(r["id"], r["full_name"])' <<< "$json"
    fi
}

confirm_repo() {
    # Resolve the repository by its number before running anything from it.
    # An explicit MARZNESHIN_REPO is the operator's choice.
    local id found
    if [ -n "${MARZNESHIN_REPO:-}" ]; then
        found=$(repo_lookup "repos/$MARZNESHIN_REPO") || found=""
    else
        id=$PUBLISHER_ID
        if [ -r "$CONFIG_DIR/repository_id" ]; then
            id=$(cat -- "$CONFIG_DIR/repository_id")
        fi
        found=$(repo_lookup "repositories/$id") || found=""
        if [ -n "$found" ] && [ ! -r "$CONFIG_DIR/repository_id" ] && [[ "${found#* }" != "$FETCH_REPO" ]]; then
            # Saved before numbers were: an old name of the same repository,
            # or another one that the operator has to confirm.
            local other
            other=$(repo_lookup "repos/$FETCH_REPO") || other=""
            if [[ "${other%% *}" != "$id" ]]; then
                colorized_echo red "The saved name $FETCH_REPO does not belong to the known publisher, which is now ${found#* }."
                colorized_echo red "To update from the publisher, run once: sudo MARZNESHIN_REPO=${found#* } marzneshin update"
                colorized_echo red "Use MARZNESHIN_REPO=$FETCH_REPO only if that is your own fork."
                exit 1
            fi
        fi
    fi
    if ! [[ "$found" =~ ^[0-9]+\ [A-Za-z0-9-]+/[A-Za-z0-9._-]+$ ]]; then
        colorized_echo red "Could not confirm the publishing repository with GitHub. Nothing was changed."
        exit 1
    fi
    REPO_ID=${found%% *}
    # The installed image still has the saved name, whatever was chosen now.
    SAVED_REPO=$(MARZNESHIN_REPO=""; resolve_repo && echo "$FETCH_REPO") || SAVED_REPO=$FETCH_REPO
    FETCH_REPO=${found#* }
}

save_repo() {
    printf '%s\n' "$FETCH_REPO" > "$CONFIG_DIR/repository"
    printf '%s\n' "$REPO_ID" > "$CONFIG_DIR/repository_id"
}

download_marzneshin_script() {
    # Download to a temp file first so a failed download never replaces
    # the installed script with an empty or error page.
    local tmp url="https://raw.githubusercontent.com/$FETCH_REPO/master/script.sh"
    tmp=$(mktemp)
    if ! fetch_repo_file "$url" -o "$tmp" || ! test -s "$tmp" || ! bash -n "$tmp"; then
        rm -f "$tmp"
        colorized_echo red "Failed to download $url"
        if [ -z "${GITHUB_TOKEN:-}" ]; then
            colorized_echo red "For a private repository, set GITHUB_TOKEN"
        fi
        exit 1
    fi
    local staged
    staged=$(mktemp /usr/local/bin/.marzneshin.XXXXXX)
    install -m 755 "$tmp" "$staged"
    mv -f "$staged" /usr/local/bin/marzneshin
    rm -f "$tmp"
}

install_marzneshin_script() {
    colorized_echo blue "Installing marzneshin script"
    if [ -z "${GITHUB_TOKEN:-}" ] && [ -f "$0" ] && ! [ "$0" -ef /usr/local/bin/marzneshin ]; then
        install -m 755 "$0" /usr/local/bin/marzneshin
    else
        if ! resolve_repo; then
            colorized_echo red "Set MARZNESHIN_REPO to the GitHub owner/repository."
            exit 1
        fi
        confirm_repo
        download_marzneshin_script
    fi
    colorized_echo green "marzneshin script installed successfully"
}

new_password() {
    od -An -N32 -tx1 /dev/urandom | tr -d ' \n'
}

install_marzneshin() (
    local database=$1 nightly=$2 tag=latest
    local source="https://raw.githubusercontent.com/$FETCH_REPO/master"
    local tmp image name
    if [ "$nightly" = true ]; then
        tag=nightly
    fi
    image="ghcr.io/${FETCH_REPO,,}-panel:$tag"
    umask 077
    tmp=$(mktemp -d)
    trap 'rm -rf -- "$tmp"' EXIT

    if [ "$database" != sqlite ] && [ -n "$(ls -A "$DATA_DIR/mysql" 2>/dev/null)" ] &&
        ! grep -q '^DB_PASSWORD=' "$CONFIG_DIR/.env" 2>/dev/null; then
        # The passwords of an existing database are set inside it. Keep the
        # deployment that knows them.
        if ! grep -q "image: $database:" "$COMPOSE_FILE" 2>/dev/null; then
            colorized_echo red "$DATA_DIR/mysql already holds a database with an unknown password. See the migration guide."
            exit 1
        fi
        colorized_echo blue "Keeping the settings of the existing database"
        sed "/^  marzneshin:/,/^  [^[:space:]]/s#^    image: .*#    image: $image#" \
            "$COMPOSE_FILE" > "$tmp/docker-compose.yml"
    else
        colorized_echo blue "Fetching compose file"
        fetch_repo_file "$source/deploy/docker-compose-$database.yml" -o "$tmp/docker-compose.yml"
        sed -i "/^  marzneshin:/,/^  [^[:space:]]/s#^    image: [[:alnum:]_.-]\+/marzneshin:latest\$#    image: $image#" \
            "$tmp/docker-compose.yml"
    fi
    if [ "$(panel_image "$tmp/docker-compose.yml")" != "$image" ]; then
        colorized_echo red "The compose template does not contain the expected Marzneshin image."
        exit 1
    fi

    if [ ! -e "$CONFIG_DIR/.env" ]; then
        colorized_echo blue "Fetching example .env file"
        fetch_repo_file "$source/.env.example" -o "$tmp/.env"
    fi

    # Existing directories keep their mode: other services may use them.
    for name in "$DATA_DIR" "$CONFIG_DIR"; do
        if [ ! -d "$name" ]; then
            mkdir -p "$name"
        fi
    done
    if [ -f "$tmp/.env" ] && [ ! -e "$CONFIG_DIR/.env" ]; then
        install -m 600 "$tmp/.env" "$CONFIG_DIR/.env"
    fi
    if grep -q 'DB_PASSWORD' "$tmp/docker-compose.yml"; then
        chmod go-rwx "$CONFIG_DIR/.env"
        for name in DB_PASSWORD DB_ROOT_PASSWORD; do
            if ! grep -q "^$name=" "$CONFIG_DIR/.env"; then
                printf '\n%s=%s\n' "$name" "$(new_password)" >> "$CONFIG_DIR/.env"
            fi
        done
    fi
    install -m 600 "$tmp/docker-compose.yml" "$COMPOSE_FILE"
    save_repo
    colorized_echo green "Marzneshin files saved in $CONFIG_DIR"
)

install_marznode_xray_config() (
    if [ -e "$NODE_DATA_DIR/xray_config.json" ]; then
        colorized_echo blue "Keeping the existing Xray config of marznode"
        return
    fi
    umask 077
    mkdir -p "$NODE_DATA_DIR"
    fetch_repo_file "https://raw.githubusercontent.com/$FETCH_REPO/master/deploy/xray_config.json" -o "$NODE_DATA_DIR/xray_config.json"
    colorized_echo green "Sample xray config downloaded for marznode"
)

uninstall_marzneshin_script() {
    if [ -f "/usr/local/bin/marzneshin" ]; then
        colorized_echo yellow "Removing marzneshin script"
        rm "/usr/local/bin/marzneshin"
    fi
}

uninstall_marzneshin() {
    if [ -d "$CONFIG_DIR" ]; then
        colorized_echo yellow "Removing directory: $CONFIG_DIR"
        rm -r "$CONFIG_DIR"
    fi
}

uninstall_marzneshin_docker_images() {
    images=$(docker images | grep marzneshin | awk '{print $3}')

    if [ -n "$images" ]; then
        colorized_echo yellow "Removing Docker images of Marzneshin"
        for image in $images; do
            if docker rmi "$image" >/dev/null 2>&1; then
                colorized_echo yellow "Image $image removed"
            fi
        done
    fi
}

uninstall_marzneshin_data_files() {
    if [ -d "$DATA_DIR" ]; then
        colorized_echo yellow "Removing directory: $DATA_DIR"
        rm -r "$DATA_DIR"
    fi
}

uninstall_marznode_data_files() {
    if [ -d "$NODE_DATA_DIR" ]; then
        colorized_echo yellow "Removing directory: $NODE_DATA_DIR"
        rm -r "$NODE_DATA_DIR"
    fi
}


up_marzneshin() {
    $COMPOSE -f $COMPOSE_FILE -p "$APP_NAME" up -d --remove-orphans
}

down_marzneshin() {
    $COMPOSE -f $COMPOSE_FILE -p "$APP_NAME" down
}

show_marzneshin_logs() {
    $COMPOSE -f $COMPOSE_FILE -p "$APP_NAME" logs
}

follow_marzneshin_logs() {
    $COMPOSE -f $COMPOSE_FILE -p "$APP_NAME" logs -f
}

marzneshin_cli() {
    local tty=()
    if [[ ! -t 0 || ! -t 1 ]]; then tty=(-T); fi
    $COMPOSE -f "$COMPOSE_FILE" -p "$APP_NAME" exec "${tty[@]}" -e CLI_PROG_NAME="marzneshin cli" marzneshin /app/marzneshin-cli.py "$@"
}


warn_default_password() {
    if grep -qE "(PASSWORD: *[\"']?12341234|:12341234@)" "$COMPOSE_FILE"; then
        colorized_echo yellow "WARNING: the database still uses the well-known default password."
        colorized_echo yellow "Change it inside the database first, then in the settings. Follow these steps:"
        colorized_echo yellow "https://github.com/$FETCH_REPO/blob/master/docs/migration.md#database-passwords"
    fi
}

restrict_database_files() {
    # SQLite files hold signing keys and password hashes. Leave them alone
    # when the panel runs as another user, which may depend on group access.
    local id user file
    id=$($COMPOSE -f "$COMPOSE_FILE" -p "$APP_NAME" ps -aq marzneshin) || return 0
    [ -n "$id" ] || return 0
    user=$(docker inspect -f '{{.Config.User}}' "$id") || return 0
    case "$user" in
        ""|0|root|0:*|root:*) ;;
        *)
            colorized_echo yellow "The panel runs as user $user. Check the access to its database files yourself."
            return 0
        ;;
    esac
    for file in "$DATA_DIR"/*.sqlite3 "$DATA_DIR"/*.sqlite3-{wal,shm,journal}; do
        if [ -f "$file" ] && [ ! -L "$file" ]; then
            chmod go-rwx "$file"
        fi
    done
}

# Upstream migration pins the tested panel by digest. An explicit update
# moves only that service to the publishing repository's stable channel.
update_marzneshin() (
    local current image tag tmp pulled running renamed
    current=$(panel_image "$COMPOSE_FILE")
    tag=latest
    if [[ "$current" == "ghcr.io/${SAVED_REPO,,}-panel:nightly" ]]; then
        tag=nightly
    fi
    image="ghcr.io/${FETCH_REPO,,}-panel:$tag"
    if [[ "$current" == "ghcr.io/${SAVED_REPO,,}-panel:$tag" && "$current" != "$image" ]]; then
        renamed=$current
    fi
    case "$current" in
        docker.io/amiramini/marzneshin@sha256:2ce40abc703961d5782ed6437148eaf05bc45561e753d5726236ba8f3f31c1ba|"${renamed:-none}")
            docker pull "$image"
            pulled=$(docker image inspect -f '{{.Id}}' "$image")
            running=$(docker image inspect -f '{{.Id}}' "$current")
            if [[ "$pulled" == "$running" && -z "${renamed:-}" ]]; then
                echo "Already running the latest stable image."
                return
            fi
            tmp=$(mktemp "$CONFIG_DIR/.compose.XXXXXX")
            trap 'rm -f -- "$tmp"' EXIT
            sed "/^  marzneshin:/,/^  [^[:space:]]/s#^    image: .*#    image: $image#" "$COMPOSE_FILE" > "$tmp"
            [[ $(panel_image "$tmp") == "$image" ]]
            $COMPOSE -f "$tmp" -p "$APP_NAME" config --quiet
            chmod --reference="$COMPOSE_FILE" "$tmp"
            chown --reference="$COMPOSE_FILE" "$tmp"
            mv "$tmp" "$COMPOSE_FILE"
            ;;
        "ghcr.io/${FETCH_REPO,,}-panel:latest"|"ghcr.io/${FETCH_REPO,,}-panel:nightly")
            $COMPOSE -f "$COMPOSE_FILE" -p "$APP_NAME" pull marzneshin
            ;;
        *)
            colorized_echo red "Unexpected or manually pinned panel image. Review Compose before updating."
            exit 1
            ;;
    esac
    $COMPOSE -f "$COMPOSE_FILE" -p "$APP_NAME" up -d --no-deps marzneshin
    save_repo
    download_marzneshin_script
)

is_marzneshin_installed() {
    if [ -d $CONFIG_DIR ]; then
        return 0
    else
        return 1
    fi
}

is_marzneshin_up() {
    if [ -z "$($COMPOSE -f "$COMPOSE_FILE" -p "$APP_NAME" ps -q marzneshin)" ]; then
        return 1
    else
        return 0
    fi
}

install_command() {
    check_running_as_root
    if ! resolve_repo; then
        colorized_echo red "Set MARZNESHIN_REPO to the GitHub owner/repository."
        exit 1
    fi

    local fresh=false path containers
    if [[ ${1:-} == --fresh ]]; then
        fresh=true
        shift
        for path in "$CONFIG_DIR" "$DATA_DIR" "$NODE_DATA_DIR" /usr/local/bin/marzneshin; do
            if [[ -e "$path" || -L "$path" ]]; then
                colorized_echo red "Existing installation files found. See the migration guide."
                exit 1
            fi
        done
    elif is_marzneshin_installed; then
        colorized_echo red "Marzneshin is already installed at $CONFIG_DIR"
        read -rp "Do you want to override the previous installation? (y/n) "
        if [[ ! $REPLY =~ ^[Yy]$ ]]; then
            colorized_echo red "Aborted installation"
            exit 1
        fi
    fi
    detect_os
    if ! command -v jq >/dev/null 2>&1; then
        install_package jq
    fi
    if ! command -v curl >/dev/null 2>&1; then
        install_package curl
    fi
    confirm_repo
    if ! command -v docker >/dev/null 2>&1; then
        install_docker
    fi
    ensure_docker_running
    install_compose
    if $fresh; then
        containers=$(docker ps -aq --filter "label=com.docker.compose.project=$APP_NAME")
        if [[ -n "$containers" ]]; then
            colorized_echo red "Existing Compose project found. See the migration guide."
            exit 1
        fi
    fi
	
    database="sqlite"
	nightly=false
 
	while [[ "$#" -gt 0 ]]; do
	    case $1 in
	        -d|--database)
		 		database="$2"
				if [[ ! $database =~ ^(sqlite|mariadb|mysql)$ ]]; then
				    echo "database could only be sqlite, mysql and mariadb."
					exit 1
				fi
	            shift
	            ;;
			-n|--nightly)
	            nightly=true
	            ;;
	        *)
	            echo "Unknown option: $1"
	            exit 1
	            ;;
	    esac
	    shift
	done

    detect_compose
    install_marzneshin_script
    install_marzneshin $database $nightly
    install_marznode_xray_config
    up_marzneshin
    if $fresh; then
        echo "Once the panel starts, run sudo marzneshin cli admin create --sudo"
    else
        follow_marzneshin_logs
    fi
}

uninstall_command() {
    check_running_as_root
    # Check if marzneshin is installed
    if ! is_marzneshin_installed; then
        colorized_echo red "Marzneshin's not installed!"
        exit 1
    fi

    read -rp "Do you really want to uninstall Marzneshin? (y/n) "
    if [[ ! $REPLY =~ ^[Yy]$ ]]; then
        colorized_echo red "Aborted"
        exit 1
    fi

    detect_compose
    if is_marzneshin_up; then
        down_marzneshin
    fi
    uninstall_marzneshin_script
    uninstall_marzneshin
    uninstall_marzneshin_docker_images

    read -rp "Do you want to remove marzneshin & marznode data files too ($NODE_DATA_DIR, $DATA_DIR)? (y/n) "
    if [[ ! $REPLY =~ ^[Yy]$ ]]; then
        colorized_echo green "Marzneshin uninstalled successfully"
    else
        uninstall_marzneshin_data_files
	uninstall_marznode_data_files
        colorized_echo green "Marzneshin uninstalled successfully"
    fi
}

up_command() {
    help() {
        colorized_echo red "Usage: $0 up [options]"
        echo ""
        echo "OPTIONS:"
        echo "  -h, --help        display this help message"
        echo "  -n, --no-logs     do not follow logs after starting"
    }

    local no_logs=false
    while [[ "$#" -gt 0 ]]; do
        case "$1" in
            -n|--no-logs)
                no_logs=true
            ;;
            -h|--help)
                help
                exit 0
            ;;
            *)
                echo "Error: Invalid option: $1" >&2
                help
                exit 0
            ;;
        esac
        shift
    done

    # Check if marzneshin is installed
    if ! is_marzneshin_installed; then
        colorized_echo red "Marzneshin is not installed!"
        exit 1
    fi

    detect_compose

    if is_marzneshin_up; then
        colorized_echo red "Marzneshin is already up"
        exit 1
    fi

    up_marzneshin
    if [ "$no_logs" = false ]; then
        follow_marzneshin_logs
    fi
}

down_command() {

    # Check if marzneshin is installed
    if ! is_marzneshin_installed; then
        colorized_echo red "Marzneshin's not installed!"
        exit 1
    fi

    detect_compose

    if ! is_marzneshin_up; then
        colorized_echo red "Marzneshin's already down"
        exit 1
    fi

    down_marzneshin
}

restart_command() {
    help() {
        colorized_echo red "Usage: $0 restart [options]"
        echo
        echo "OPTIONS:"
        echo "  -h, --help        display this help message"
        echo "  -n, --no-logs     do not follow logs after starting"
    }

    local no_logs=false
    while [[ "$#" -gt 0 ]]; do
        case "$1" in
            -n|--no-logs)
                no_logs=true
            ;;
            -h|--help)
                help
                exit 0
            ;;
            *)
                echo "Error: Invalid option: $1" >&2
                help
                exit 0
            ;;
        esac
        shift
    done

    # Check if marzneshin is installed
    if ! is_marzneshin_installed; then
        colorized_echo red "Marzneshin's not installed!"
        exit 1
    fi

    detect_compose

    down_marzneshin
    up_marzneshin
    if [ "$no_logs" = false ]; then
        follow_marzneshin_logs
    fi
}

status_command() {

    # Check if marzneshin is installed
    if ! is_marzneshin_installed; then
        echo -n "Status: "
        colorized_echo red "Not Installed"
        exit 1
    fi

    detect_compose

    if ! is_marzneshin_up; then
        echo -n "Status: "
        colorized_echo blue "Down"
        exit 1
    fi

    echo -n "Status: "
    colorized_echo green "Up"

    json=$($COMPOSE -f "$COMPOSE_FILE" -p "$APP_NAME" ps -a --format=json)
    # Print out the service names and statuses
    echo "$json" | jq -r 'if type == "array" then .[] else . end | "\(.Service) \(.State)"' |
    while read -r service state; do
        echo -n "- $service: "
        if [ "$state" == "running" ]; then
            colorized_echo green "$state"
        else
            colorized_echo red "$state"
        fi
    done
}

logs_command() {
    help() {
        colorized_echo red "Usage: marzneshin logs [options]"
        echo ""
        echo "OPTIONS:"
        echo "  -h, --help        display this help message"
        echo "  -n, --no-follow   do not show follow logs"
    }

    local no_follow=false
    while [[ "$#" -gt 0 ]]; do
        case "$1" in
            -n|--no-follow)
                no_follow=true
            ;;
            -h|--help)
                help
                exit 0
            ;;
            *)
                echo "Error: Invalid option: $1" >&2
                help
                exit 0
            ;;
        esac
        shift
    done

    # Check if marzneshin is installed
    if ! is_marzneshin_installed; then
        colorized_echo red "Marzneshin is not installed!"
        exit 1
    fi

    detect_compose

    if ! is_marzneshin_up; then
        colorized_echo red "Marzneshin is not up."
        exit 1
    fi

    if [ "$no_follow" = true ]; then
        show_marzneshin_logs
    else
        follow_marzneshin_logs
    fi
}

cli_command() {
    # Check if marzneshin is installed
    if ! is_marzneshin_installed; then
        colorized_echo red "Marzneshin is not installed!"
        exit 1
    fi

    detect_compose

    if ! is_marzneshin_up; then
        colorized_echo red "Marzneshin is not up."
        exit 1
    fi

    marzneshin_cli "$@"
}

update_command() {
    check_running_as_root
    # Check if marzneshin is installed
    if ! is_marzneshin_installed; then
        colorized_echo red "Marzneshin is not installed!"
        exit 1
    fi

    detect_compose

    if ! resolve_repo; then
        colorized_echo red "Cannot determine the publishing repository. Check $CONFIG_DIR/repository."
        exit 1
    fi
    confirm_repo
    colorized_echo blue "Checking panel updates from $FETCH_REPO"
    update_marzneshin
    restrict_database_files

    colorized_echo blue "Marzneshin updated successfully"
    warn_default_password
}


# Optional: encrypt and authenticate the connection between the panel and the
# node on this host. The default is a plain connection over loopback.
node_tls_command() (
    check_running_as_root
    if ! is_marzneshin_installed; then
        colorized_echo red "Marzneshin is not installed!"
        exit 1
    fi
    detect_compose
    local tmp backup="$COMPOSE_FILE.before-node-tls"
    if ! sed -n '/^  marznode:/,/^  [^[:space:]]/p' "$COMPOSE_FILE" | grep -qE '^      INSECURE: *"?[Tt]rue"?$'; then
        colorized_echo red "Expected a marznode service with INSECURE set to \"True\". Nothing was changed."
        exit 1
    fi
    umask 077
    tmp=$(mktemp -d "$CONFIG_DIR/.node-tls.XXXXXX")
    trap 'rm -rf -- "$tmp"' EXIT

    # Fails before any change on a panel version without this command.
    if ! marzneshin_cli node certificate < /dev/null > "$tmp/client.pem" ||
        ! grep -q 'BEGIN CERTIFICATE' "$tmp/client.pem"; then
        colorized_echo red "Could not read the panel certificate. Start and update the panel first."
        exit 1
    fi
    awk '
        /^  [^ ]/ { node = /^  marznode:/ }
        node && /^      (INSECURE|SSL_KEY_FILE|SSL_CERT_FILE|SSL_CLIENT_CERT_FILE):/ { next }
        { print }
        node && /^    environment:/ {
            print "      INSECURE: \"False\""
            print "      SSL_KEY_FILE: \"/var/lib/marznode/server.key\""
            print "      SSL_CERT_FILE: \"/var/lib/marznode/server.cert\""
            print "      SSL_CLIENT_CERT_FILE: \"/var/lib/marznode/client.pem\""
        }
    ' "$COMPOSE_FILE" > "$tmp/docker-compose.yml"
    $COMPOSE --project-directory "$CONFIG_DIR" -f "$tmp/docker-compose.yml" -p "$APP_NAME" config --quiet

    install -m 600 "$tmp/client.pem" "$NODE_DATA_DIR/client.pem"
    cp -p "$COMPOSE_FILE" "$backup"
    # The panel changes first: this fails if it has no plain local node.
    marzneshin_cli node use-tls < /dev/null
    chmod --reference="$COMPOSE_FILE" "$tmp/docker-compose.yml"
    mv "$tmp/docker-compose.yml" "$COMPOSE_FILE"
    $COMPOSE -f "$COMPOSE_FILE" -p "$APP_NAME" up -d --no-deps marznode
    $COMPOSE -f "$COMPOSE_FILE" -p "$APP_NAME" restart marzneshin
    for _ in 1 2 3 4 5 6 7 8 9 10; do
        if [ -s "$NODE_DATA_DIR/server.key" ]; then break; fi
        sleep 1
    done
    if [ -f "$NODE_DATA_DIR/server.key" ]; then
        chmod go-rwx "$NODE_DATA_DIR/server.key"
    fi
    colorized_echo green "The panel and the local node now use mutual TLS. Check that the node is healthy in the dashboard."
    colorized_echo blue "The previous Compose file is $backup"
)

usage() {
    colorized_echo red "Usage: $0 [command]"
    echo
    echo "Commands:"
    echo "  up              Start services"
    echo "  down            Stop services"
    echo "  restart         Restart services"
    echo "  status          Show status"
    echo "  logs            Show logs"
    echo "  cli             Marzneshin command-line interface"
    echo "  node-tls        Use mutual TLS between the panel and the local node (optional)"
    echo "  install         Install Marzneshin"
    echo "  update          Update latest version"
    echo "  uninstall       Uninstall Marzneshin"
    echo "  install-script  Install Marzneshin script"
    echo
}

case "$1" in
    up)
    shift; up_command "$@";;
    down)
    shift; down_command "$@";;
    restart)
    shift; restart_command "$@";;
    status)
    shift; status_command "$@";;
    logs)
    shift; logs_command "$@";;
    cli)
    shift; cli_command "$@";;
    node-tls)
    shift; node_tls_command "$@";;
    install)
    shift; install_command "$@";;
    update)
    shift; update_command "$@";;
    uninstall)
    shift; uninstall_command "$@";;
    install-script)
    shift; install_marzneshin_script "$@";;
    *)
    usage;;
esac
