#!/usr/bin/env bash
set -euo pipefail
export PATH=/usr/sbin:/usr/bin:/sbin:/bin
if [[ ${EUID} -ne 0 || $# -ne 1 || ( $1 != --inspect && $1 != --cycle-dashboard ) ]]; then
    echo 'Usage: sudo bash scripts/verify-host.sh --inspect|--cycle-dashboard' >&2
    exit 2
fi
PORT=$(sed -n 's/^LITTLEGATEWAY_PORT=//p' /etc/littlegateway/service.env)
[[ $PORT =~ ^[0-9]{4,5}$ ]]
snapshot() {
    tailscale debug prefs | python3 -c 'import json,sys; p=json.load(sys.stdin); print(json.dumps({k:p.get(k) for k in ("AdvertiseRoutes","CorpDNS","ExitNodeID","ExitNodeIP","RouteAll","WantRunning")}, sort_keys=True))'
}
ready() {
    for attempt in {1..15}; do
        if curl --noproxy '*' --silent --fail --max-time 2 "http://127.0.0.1:$PORT/ready"; then return 0; fi
        sleep 1
    done
    return 1
}
systemctl is-enabled littlegateway.service
for unit in littlegateway.service littlegateway-agent.service tailscaled.service; do
    systemctl is-active "$unit"
done
test "$(cat /proc/sys/net/ipv4/ip_forward)" = 1
LISTENERS=$(ss -H -ltn "sport = :$PORT")
if [[ -z $LISTENERS ]] || ! awk -v host="127.0.0.1:$PORT" 'NF && $4 != host { exit 1 }' <<<"$LISTENERS"; then
    echo 'Loopback-only listener verification failed.' >&2
    exit 1
fi
ss -H -ltnp "sport = :$PORT"
ready
printf '\n'
systemd-analyze verify /etc/systemd/system/littlegateway{,-agent,-control}.service /etc/systemd/system/littlegateway-control.socket
systemctl show littlegateway.service --property=User,Group,MainPID,MemoryCurrent,CPUUsageNSec,LimitAS,NoNewPrivileges,CapabilityBoundingSet
PID=$(systemctl show littlegateway.service --property=MainPID --value)
ps -p "$PID" -o user,pid,%cpu,rss,etime
test "$(ps -p "$PID" -o uid= | xargs)" = "$(id -u littlegateway)"
(
    cd /opt/littlegateway/current
    ORIGIN=$(.venv/bin/python -c 'import yaml; print(yaml.safe_load(open("/etc/littlegateway/config.yaml"))["public_origin"])')
    LOGIN=$(.venv/bin/python -c 'import yaml; print(yaml.safe_load(open("/etc/littlegateway/config.yaml"))["admins"][0])')
    HOST=${ORIGIN#https://}
    URL="http://127.0.0.1:$PORT/api/status"
    unauthorized=$(curl --noproxy '*' --silent --output /dev/null --write-out '%{http_code}' --max-time 3 \
        "$URL" -H "Host: $HOST" -H 'Tailscale-User-Login: localhost-check@example.invalid')
    spoofed=$(runuser -u littlegateway -- curl --noproxy '*' --silent --output /dev/null --write-out '%{http_code}' \
        --max-time 3 "$URL" -H "Host: $HOST" -H "Tailscale-User-Login: $LOGIN")
    test "$unauthorized" = 403
    test "$spoofed" = 403
    printf 'Unknown identity and unprivileged allowlisted-header spoof: HTTP %s and %s.\n' "$unauthorized" "$spoofed"
)
tailscale serve status
if [[ $1 == --cycle-dashboard ]]; then
    BASELINE=$(snapshot)
    TAILSCALE_PID=$(systemctl show tailscaled.service --property=MainPID --value)
    trap 'systemctl start littlegateway.service' EXIT
    systemctl stop littlegateway.service
    systemctl is-active --quiet tailscaled.service
    test "$(systemctl show tailscaled.service --property=MainPID --value)" = "$TAILSCALE_PID"
    test "$(cat /proc/sys/net/ipv4/ip_forward)" = 1
    test "$(snapshot)" = "$BASELINE"
    systemctl start littlegateway.service
    ready
    printf '\n'
    systemctl is-active --quiet tailscaled.service
    test "$(systemctl show tailscaled.service --property=MainPID --value)" = "$TAILSCALE_PID"
    test "$(snapshot)" = "$BASELINE"
    trap - EXIT
    printf '%s\n' 'Dashboard stop/start preserved the Tailscale process, forwarding and routing preferences.'
fi
