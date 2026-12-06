#!/usr/bin/env bash
set -euo pipefail
if [[ $# -ne 1 ]]; then
    echo 'Usage: bash scripts/create-release.sh /absolute/path/littlegateway-release.tar.gz' >&2
    exit 2
fi
ROOT=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
if [[ $1 != /* || ! -s "$ROOT/frontend/dist/index.html" ]]; then
    echo 'Build frontend/dist and provide an absolute output path.' >&2
    exit 2
fi
COPYFILE_DISABLE=1 tar --no-xattrs --no-acls --exclude=__pycache__ --exclude='*.pyc' --exclude=.DS_Store -C "$ROOT" -czf "$1" \
    backend agent deploy/serve.sh deploy/gateway.py deploy/__init__.py \
    deploy/littlegateway.service deploy/littlegateway-agent.service \
    deploy/littlegateway-control.service deploy/littlegateway-control.socket \
    frontend/dist scripts/verify-host.sh config.example.yaml install.sh uninstall.sh README.md LICENSE
