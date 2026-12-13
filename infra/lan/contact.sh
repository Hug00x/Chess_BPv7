#!/usr/bin/env bash
# Contactos na montagem de dois portáteis. Corre no portátil A e só mexe no
# contentor do relay: os dois contactos passam por ele, por isso um único lado
# chega para os abrir e fechar. As regras usam a sub-rede interna Terra-relay em
# vez do IP do portátil B, que pode chegar traduzido (NAT do Docker/WSL).
# Mesma interface que infra/contact.sh: open|close earth-sat|sat-moon | restore | status
set -euo pipefail
LAN_ROOT=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
COMPOSE=(docker compose --env-file "$LAN_ROOT/.env" -f "$LAN_ROOT/compose.terra.yml")
TERRA_SAT_SUBNET=172.31.71.0/24

# Correspondência de cada contacto, por sentido (INPUT usa origem, OUTPUT destino).
match() {
    local pair=$1 direction=$2
    case "$pair/$direction" in
        earth-sat/INPUT) echo "-s $TERRA_SAT_SUBNET" ;;
        earth-sat/OUTPUT) echo "-d $TERRA_SAT_SUBNET" ;;
        sat-moon/INPUT) echo "! -i lo ! -s $TERRA_SAT_SUBNET" ;;
        sat-moon/OUTPUT) echo "! -o lo ! -d $TERRA_SAT_SUBNET" ;;
        *) echo "Contacto inválido: $pair" >&2; exit 2 ;;
    esac
}

rule() {
    local action=$1 pair=$2
    "${COMPOSE[@]}" exec -T relay bash -s -- "$action" "$(match "$pair" INPUT)" "$(match "$pair" OUTPUT)" <<'CONTAINER'
set -euo pipefail
action=$1
declare -A matches=([INPUT]=$2 [OUTPUT]=$3)
for direction in INPUT OUTPUT; do
    chain="DTN_LAN_${direction}"
    iptables -w -N "$chain" 2>/dev/null || true
    iptables -w -C "$direction" -j "$chain" 2>/dev/null || iptables -w -I "$direction" 1 -j "$chain"
    # Os RST passam: o REJECT do relay termina logo a sessão TCPCL nos dois lados,
    # em vez de a deixar congelada (ver infra/contact.sh e docs/execucao.md).
    reset=(-p tcp --tcp-flags RST RST -j RETURN)
    iptables -w -C "$chain" "${reset[@]}" 2>/dev/null || iptables -w -I "$chain" 1 "${reset[@]}"
    read -r -a where <<< "${matches[$direction]}"
    args=(-p tcp "${where[@]}" -j REJECT --reject-with tcp-reset)
    if [[ $action == close ]]; then
        iptables -w -C "$chain" "${args[@]}" 2>/dev/null || iptables -w -A "$chain" "${args[@]}"
    else
        while iptables -w -C "$chain" "${args[@]}" 2>/dev/null; do iptables -w -D "$chain" "${args[@]}"; done
    fi
done
CONTAINER
    printf '%s %s %s\n' "$(date -u +%FT%TZ)" "$pair" "$action"
}

state() {
    local -a where
    read -r -a where <<< "$(match "$1" OUTPUT)"
    if "${COMPOSE[@]}" exec -T relay iptables -w -C DTN_LAN_OUTPUT -p tcp "${where[@]}" \
        -j REJECT --reject-with tcp-reset 2>/dev/null; then echo closed; else echo open; fi
}

case "${1:-}" in
    open|close) [[ $# == 2 ]] || exit 2; rule "$1" "$2" ;;
    restore) rule open earth-sat; rule open sat-moon ;;
    status) printf '{"earth-sat":"%s","sat-moon":"%s"}\n' "$(state earth-sat)" "$(state sat-moon)" ;;
    *) echo "Uso: bash infra/lan/contact.sh open|close earth-sat|sat-moon | restore | status" >&2; exit 2 ;;
esac
