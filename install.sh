#!/usr/bin/env bash
set -Eeuo pipefail
umask 077

if [[ ${EUID} -ne 0 ]]; then
    echo 'Run this installer as the host administrator using sudo.' >&2
    exit 2
fi
export PATH=/usr/sbin:/usr/bin:/sbin:/bin
SOURCE=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
APP=/opt/littlegateway
ETC=/etc/littlegateway
DATA=/var/lib/littlegateway
BACKUPS=/var/backups/littlegateway
UNITS=(littlegateway.service littlegateway-agent.service littlegateway-control.socket littlegateway-control.service)
PLAN=()
WITH_PACKAGES=0
while (($#)); do
    case "$1" in
        --admin|--port|--https-port)
            if (($# < 2)) || [[ $2 == -* ]]; then
                echo "Missing value for $1" >&2
                exit 2
            fi
            PLAN+=("$1" "$2")
            shift 2
            ;;
        --install-deps) WITH_PACKAGES=1; shift ;;
        *) echo "Unsupported option: $1" >&2; exit 2 ;;
    esac
done
if [[ $(uname -s) != Linux ]] || [[ ! -d /run/systemd/system ]]; then
    echo 'A Linux host with systemd running is required.' >&2
    exit 1
fi
if [[ ! -s "$SOURCE/frontend/dist/index.html" || ! -d "$SOURCE/frontend/dist/assets" ]]; then
    echo 'Build the frontend on the development machine before transferring the release.' >&2
    exit 1
fi
exec 9>/run/lock/littlegateway-install.lock
flock -x 9
for tool in tailscale systemctl systemd-analyze python3; do
    command -v "$tool" >/dev/null || { echo "Missing $tool." >&2; exit 1; }
done
systemctl is-active --quiet tailscaled.service
if [[ $(systemctl show -p User --value tailscaled.service) != '' &&
      $(systemctl show -p User --value tailscaled.service) != root &&
      $(systemctl show -p User --value tailscaled.service) != 0 ]]; then
    echo 'Tailscale Serve must use the trusted root-owned local proxy.' >&2
    exit 1
fi
if [[ $(cat /proc/sys/net/ipv4/ip_forward) != 1 ]]; then
    echo 'IPv4 forwarding is currently disabled. The dashboard will report this state.' >&2
fi
if ((WITH_PACKAGES)); then
    DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends --no-upgrade python3-venv iproute2 iputils-ping traceroute curl
fi
for tool in ss getent curl; do
    command -v "$tool" >/dev/null || { echo "Missing $tool. Use --install-deps if authorized." >&2; exit 1; }
done
python3 -c 'import sys; sys.exit(sys.version_info < (3, 11))' || {
    echo 'Python 3.11 or later is required.' >&2
    exit 1
}
if ! getent passwd littlegateway >/dev/null; then
    useradd --system --user-group --no-create-home --home-dir "$DATA" --shell /usr/sbin/nologin littlegateway
fi
if [[ $(id -u littlegateway) == 0 || $(id -gn littlegateway) != littlegateway ]]; then
    echo 'The existing littlegateway account is unsuitable.' >&2
    exit 1
fi
for directory in "$APP" "$APP/releases" "$ETC" "$DATA" "$BACKUPS"; do
    if [[ -L "$directory" ]]; then
        echo "Refusing to use a symlink at $directory" >&2
        exit 1
    fi
done
getent group video >/dev/null || { echo 'The Debian video group is missing.' >&2; exit 1; }
install -d -m 0755 "$APP" "$APP/releases"
install -d -m 0750 -o root -g littlegateway "$ETC"
install -d -m 0750 -o littlegateway -g littlegateway "$DATA"
install -d -m 0700 "$BACKUPS"

RELEASE=$(mktemp -d "$APP/releases/release.XXXXXXXX")
PLAN_DIR=$(mktemp -d "$ETC/.plan.XXXXXXXX")
BACKUP=$(mktemp -d "$BACKUPS/backup-$(date -u +%Y%m%dT%H%M%SZ).XXXXXXXX")
OLD_LINK=$(readlink "$APP/current" || true)
if [[ -e "$APP/current" && ! -L "$APP/current" ]]; then
    echo "Expected $APP/current to be a release symlink." >&2
    exit 1
fi
if [[ -n $OLD_LINK && ( $OLD_LINK != "$APP/releases/release."* || ! -d $OLD_LINK ) ]]; then
    echo 'The previous release symlink is invalid.' >&2
    exit 1
fi
CHANGED=0
declare -A OLD_ACTIVE OLD_ENABLED
replace_link() {
    local next="$APP/.current-new.$$"
    rm -f -- "$next"
    ln -s "$1" "$next"
    mv -Tf "$next" "$APP/current"
}
rollback() {
    local rc=$?
    if ((rc != 0)); then
        set +e
        echo "Installation failed. Previous configuration backup: $BACKUP" >&2
        if ((CHANGED)); then
            for unit in "${UNITS[@]}"; do
                if [[ ${OLD_ENABLED[$unit]} != enabled ]]; then
                    systemctl disable "$unit" >/dev/null 2>&1 || true
                fi
            done
            if [[ -n "$OLD_LINK" ]]; then
                replace_link "$OLD_LINK"
            else
                rm -f "$APP/current"
            fi
            for name in config.yaml service.env; do
                if [[ -f "$BACKUP/$name" ]]; then cp -p "$BACKUP/$name" "$ETC/$name"; else rm -f "$ETC/$name"; fi
            done
            for unit in "${UNITS[@]}"; do
                file="/etc/systemd/system/$unit"
                if [[ -f "$BACKUP/$unit" ]]; then cp -p "$BACKUP/$unit" "$file"; else rm -f "$file"; fi
            done
            systemctl daemon-reload
            for unit in "${UNITS[@]}"; do
                if [[ ${OLD_ENABLED[$unit]} == enabled ]]; then
                    systemctl enable "$unit"
                fi
                if [[ ${OLD_ACTIVE[$unit]} == active ]]; then
                    systemctl restart "$unit"
                else
                    systemctl stop "$unit"
                fi
            done
        fi
        if [[ $(readlink "$APP/current" || true) != "$RELEASE" ]]; then
            rm -rf -- "$RELEASE"
        fi
    fi
    rm -rf -- "$PLAN_DIR"
}
trap rollback EXIT

tar -C "$SOURCE" --exclude=__pycache__ --exclude='*.pyc' -cf - backend agent deploy frontend/dist scripts config.example.yaml README.md LICENSE install.sh uninstall.sh |
    tar -C "$RELEASE" --no-same-owner --no-same-permissions -xf -
if [[ -n $(find "$RELEASE" -type l -print -quit) ]]; then
    echo 'The release must contain regular files and directories only.' >&2
    exit 1
fi
find "$RELEASE" -type d -exec chmod 0755 {} +
find "$RELEASE" -type f -exec chmod 0644 {} +
chmod 0755 "$RELEASE/deploy/serve.sh" "$RELEASE/install.sh" "$RELEASE/uninstall.sh"
python3 -m venv "$RELEASE/.venv" || {
    echo 'Installing the virtual environment failed. Check the python3-venv package.' >&2
    exit 1
}
"$RELEASE/.venv/bin/pip" --disable-pip-version-check --no-cache-dir install --only-binary=:all: -r "$RELEASE/backend/requirements.txt"
chmod -R a+rX "$RELEASE/.venv"
PORT=$(cd "$RELEASE" && .venv/bin/python -B -m deploy.gateway plan --example config.example.yaml --output "$PLAN_DIR" "${PLAN[@]}")
for name in config.yaml service.env serve-owned.json enable-controls; do
    if [[ -f "$ETC/$name" ]]; then cp -p "$ETC/$name" "$BACKUP/$name"; fi
done
cp -p "$PLAN_DIR/serve-before.json" "$BACKUP/serve-before.json"
if [[ -f "$DATA/metrics.sqlite3" ]]; then
    python3 - "$DATA/metrics.sqlite3" "$BACKUP/metrics.sqlite3" <<'PY'
import sqlite3
import sys
from contextlib import closing
from pathlib import Path

with closing(sqlite3.connect(Path(sys.argv[1]).as_uri() + "?mode=ro", uri=True)) as source:
    with closing(sqlite3.connect(sys.argv[2])) as destination:
        source.backup(destination)
PY
fi
for unit in "${UNITS[@]}"; do
    OLD_ACTIVE[$unit]=$(systemctl is-active "$unit" || true)
    OLD_ENABLED[$unit]=$(systemctl is-enabled "$unit" 2>/dev/null || true)
    if [[ -f "/etc/systemd/system/$unit" ]]; then cp -p "/etc/systemd/system/$unit" "$BACKUP/$unit"; fi
done
CHANGED=1
mv -Tf "$PLAN_DIR/config.yaml" "$ETC/config.yaml"
mv -Tf "$PLAN_DIR/service.env" "$ETC/service.env"
replace_link "$RELEASE"
for unit in "${UNITS[@]}"; do
    install -m 0644 "$RELEASE/deploy/$unit" "/etc/systemd/system/$unit"
done
systemd-analyze verify "${UNITS[@]/#//etc/systemd/system/}"
systemctl daemon-reload
systemctl restart littlegateway-agent.service littlegateway.service
for attempt in {1..15}; do
    if curl --noproxy '*' --silent --fail --max-time 2 "http://127.0.0.1:$PORT/ready"; then break; fi
    if ((attempt == 15)); then
        journalctl --no-pager -n 15 -u littlegateway.service >&2
        exit 1
    fi
    sleep 1
done
systemctl enable littlegateway-agent.service littlegateway.service
if [[ ${OLD_ACTIVE[littlegateway-control.service]} == active ]]; then
    systemctl restart littlegateway-control.service
fi
for unit in tailscaled.service littlegateway.service littlegateway-agent.service; do
    systemctl is-active --quiet "$unit"
done
systemctl is-enabled --quiet littlegateway.service
printf '\nInstalled release %s on 127.0.0.1:%s\nBackup: %s\n' "$RELEASE" "$PORT" "$BACKUP"
