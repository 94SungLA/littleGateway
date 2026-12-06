#!/usr/bin/env bash
set -euo pipefail
export PATH=/usr/sbin:/usr/bin:/sbin:/bin
if [[ ${EUID} -ne 0 || $# -ne 1 || ( $1 != enable && $1 != disable ) ]]; then
    echo 'Usage: sudo /opt/littlegateway/current/deploy/serve.sh enable|disable' >&2
    exit 2
fi
exec 9>/run/lock/littlegateway-install.lock
flock -x 9
cd /opt/littlegateway/current
exec .venv/bin/python -B -m deploy.gateway "$1"
