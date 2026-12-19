#!/usr/bin/env bash
set -e

APP_NAME="marzneshin"
NODE_NAME="marznode"
CONFIG_DIR="/etc/opt/$APP_NAME"
DATA_DIR="/var/lib/$APP_NAME"
NODE_DATA_DIR="/var/lib/$NODE_NAME"
COMPOSE_FILE="$CONFIG_DIR/docker-compose.yml"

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
        download_marzneshin_script
    fi
    colorized_echo green "marzneshin script installed successfully"
}

install_marzneshin() (
    local database=$1 nightly=$2 tag=latest
    local source="https://raw.githubusercontent.com/$FETCH_REPO/master"
    local upstream="https://raw.githubusercontent.com/marzneshin/marzneshin/master"
    local templates="https://raw.githubusercontent.com/marzneshin/marzneshin-deploy/master"
    local tmp image
    if [ "$nightly" = true ]; then
        tag=nightly
    fi
    image="ghcr.io/${FETCH_REPO,,}-panel:$tag"
    tmp=$(mktemp -d)
    trap 'rm -rf -- "$tmp"' EXIT

    colorized_echo blue "Fetching compose file"
    curl -fsSL "$templates/docker-compose-$database.yml" -o "$tmp/docker-compose.yml"
    sed -i "/^  marzneshin:/,/^  [^[:space:]]/s#^    image: [[:alnum:]_.-]\\+/marzneshin:latest\$#    image: $image#" \
        "$tmp/docker-compose.yml"
    if [ "$(panel_image "$tmp/docker-compose.yml")" != "$image" ]; then
        colorized_echo red "The compose template does not contain the expected Marzneshin image."
        exit 1
    fi

    if [ ! -e "$CONFIG_DIR/.env" ]; then
        colorized_echo blue "Fetching example .env file"
        if [ -n "${GITHUB_TOKEN:-}" ]; then
            fetch_repo_file "$source/.env.example" -o "$tmp/.env"
        else
            curl -fsSL "$upstream/.env.example" -o "$tmp/.env"
        fi
    fi

    mkdir -p "$DATA_DIR" "$CONFIG_DIR"
    if [ -f "$tmp/.env" ] && [ ! -e "$CONFIG_DIR/.env" ]; then
        install -m 600 "$tmp/.env" "$CONFIG_DIR/.env"
    fi
    install -m 644 "$tmp/docker-compose.yml" "$COMPOSE_FILE"
    printf '%s\n' "$FETCH_REPO" > "$CONFIG_DIR/repository"
    colorized_echo green "Marzneshin files saved in $CONFIG_DIR"
)

install_marznode_xray_config() {
    mkdir -p "$NODE_DATA_DIR"
    curl -fsSL "https://raw.githubusercontent.com/marzneshin/marznode/master/xray_config.json" -o "$NODE_DATA_DIR/xray_config.json"
    colorized_echo green "Sample xray config downloaded for marznode"
}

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


# Upstream migration pins the tested panel by digest. An explicit update
# moves only that service to the publishing repository's stable channel.
update_marzneshin() (
    local current image tmp pulled running
    current=$(panel_image "$COMPOSE_FILE")
    case "$current" in
        docker.io/amiramini/marzneshin@sha256:2ce40abc703961d5782ed6437148eaf05bc45561e753d5726236ba8f3f31c1ba)
            image="ghcr.io/${FETCH_REPO,,}-panel:latest"
            docker pull "$image"
            pulled=$(docker image inspect -f '{{.Id}}' "$image")
            running=$(docker image inspect -f '{{.Id}}' "$current")
            if [[ "$pulled" == "$running" ]]; then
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
    colorized_echo blue "Checking panel updates from $FETCH_REPO"
    update_marzneshin

    colorized_echo blue "Marzneshin updated successfully"
}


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
