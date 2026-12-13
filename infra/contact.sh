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
    if [[ $direction == INPUT ]]; then
        # O REJECT da cadeia OUTPUT responde com um RST entregue localmente, «vindo» do par.
        # Sem esta exceção a regra de INPUT descartava-o: as ligações TCP já abertas ficavam
        # congeladas e a retransmissão TCP entregava os bytes depois da reabertura, à margem
        # do BPA (até depois de o bundle expirar). Assim, usar uma ligação de um contacto
        # fechado termina a sessão TCPCL e o bundle volta à custódia do BPA. Nenhum RST real
        # atravessa o contacto fechado, porque o par também bloqueia a sua saída.
        local_reset=(-p tcp --tcp-flags RST RST -j RETURN)
        iptables -w -C "$chain" "${local_reset[@]}" 2>/dev/null \
            || iptables -w -I "$chain" 1 "${local_reset[@]}"
    fi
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

# Estado configurado de um lado da ligação: «closed» se existir a regra REJECT
# para o par na cadeia de saída; sem cadeia ou sem regra, o contacto está aberto.
side_state() {
    local node=$1 peer=$2
    if "${COMPOSE[@]}" exec -T "$node" iptables -w -C DTN_CONTACT_OUTPUT \
        -p tcp -d "$peer" --dport 4556 -j REJECT --reject-with tcp-reset 2>/dev/null; then
        echo closed
    else
        echo open
    fi
}

# Os dois lados de uma ligação têm de concordar; caso contrário é «partial».
pair_state() {
    local first second
    first=$(side_state "$1" "$2")
    second=$(side_state "$3" "$4")
    if [[ $first == "$second" ]]; then echo "$first"; else echo partial; fi
}

status() {
    printf '{"earth-sat":"%s","sat-moon":"%s"}\n' \
        "$(pair_state earth 172.30.71.3 relay 172.30.71.2)" \
        "$(pair_state relay 172.30.72.3 moon 172.30.72.2)"
}

case "${1:-}" in
    open|close) [[ $# == 2 ]] || exit 2; contact "$1" "$2" ;;
    restore) contact open earth-sat; contact open sat-moon ;;
    status) status ;;
    *) echo "Uso: bash infra/contact.sh open|close earth-sat|sat-moon | restore | status" >&2; exit 2 ;;
esac

