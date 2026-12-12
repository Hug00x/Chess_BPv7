#!/usr/bin/env bash
# Apenas regras dentro dos contentores deste Compose. Nunca altera o host.
set -euo pipefail
LAB_ROOT=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
COMPOSE=(docker compose -f "$LAB_ROOT/infra/compose.local.yml")

rule() {
    local node=$1 peer=$2 action=$3
    "${COMPOSE[@]}" exec -T "$node" bash -s -- "$peer" "$action" <<'CONTAINER'
set -euo pipefail
peer=$1
action=$2
for direction in INPUT OUTPUT; do
    chain="DTN_CONTACT_${direction}"
    iptables -w -N "$chain" 2>/dev/null || true
    iptables -w -C "$direction" -j "$chain" 2>/dev/null || iptables -w -I "$direction" 1 -j "$chain"
    if [[ $direction == INPUT ]]; then address_flag=-s; else address_flag=-d; fi
    for port_flag in --sport --dport; do
        args=(-p tcp "$address_flag" "$peer" "$port_flag" 4556 -j REJECT --reject-with tcp-reset)
        if [[ $action == close ]]; then
            iptables -w -C "$chain" "${args[@]}" 2>/dev/null || iptables -w -A "$chain" "${args[@]}"
        else
            while iptables -w -C "$chain" "${args[@]}" 2>/dev/null; do
                iptables -w -D "$chain" "${args[@]}"
            done
        fi
    done
done
CONTAINER
}

contact() {
    local action=$1 pair=$2
    case "$pair" in
        earth-sat) rule earth 172.30.71.3 "$action"; rule relay 172.30.71.2 "$action" ;;
        sat-moon) rule relay 172.30.72.3 "$action"; rule moon 172.30.72.2 "$action" ;;
        *) echo "Contacto inválido: $pair" >&2; exit 2 ;;
    esac
    printf '%s %s %s\n' "$(date -u +%FT%TZ)" "$pair" "$action"
}

case "${1:-}" in
    open|close) [[ $# == 2 ]] || exit 2; contact "$1" "$2" ;;
    restore) contact open earth-sat; contact open sat-moon ;;
    *) echo "Uso: bash infra/contact.sh open|close earth-sat|sat-moon | restore" >&2; exit 2 ;;
esac

