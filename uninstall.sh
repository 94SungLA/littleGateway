#!/usr/bin/env bash
set -euo pipefail
umask 077
export PATH=/usr/sbin:/usr/bin:/sbin:/bin
if [[ ${EUID} -ne 0 || $# -ne 0 ]]; then
    echo 'Usage: sudo bash uninstall.sh' >&2
    exit 2
fi
exec 9>/run/lock/littlegateway-install.lock
flock -x 9
if [[ -f /etc/littlegateway/serve-owned.json ]]; then
    (
        cd /opt/littlegateway/current
        .venv/bin/python -B -m deploy.gateway disable
    )
fi
for unit in littlegateway.service littlegateway-agent.service littlegateway-control.socket littlegateway-control.service; do
    if [[ -f "/etc/systemd/system/$unit" ]]; then
        systemctl stop "$unit"
        case "$unit" in
            littlegateway-control.service) ;;
            *) systemctl disable "$unit" ;;
        esac
        rm -- "/etc/systemd/system/$unit"
    fi
done
systemctl daemon-reload
# Retain config, data and backups for later recovery or reinstallation.
rm -f /opt/littlegateway/current
printf '%s\n' 'littleGateway stopped and removed from systemd. Data, configuration and release directories were preserved.'
