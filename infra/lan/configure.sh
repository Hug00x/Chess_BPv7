#!/usr/bin/env bash
# Gera infra/lan/generated/*.toml a partir de infra/config e de infra/lan/.env.
# Só muda os peers estáticos: nós, rotas e restantes opções são os do laboratório local.
set -euo pipefail
LAN_ROOT=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
CONFIG="$LAN_ROOT/../config"
OUT="$LAN_ROOT/generated"
[[ -f "$LAN_ROOT/.env" ]] || { echo "Falta $LAN_ROOT/.env (copiar de .env.example)" >&2; exit 2; }
set -a; source "$LAN_ROOT/.env"; set +a
for name in TERRA_LAN_IP LUA_LAN_IP TERRA_DTN_PORT LUA_DTN_PORT; do
    [[ -n "${!name:-}" ]] || { echo "Falta $name em .env" >&2; exit 2; }
done

mkdir -p "$OUT"
cp "$CONFIG"/*.routes "$OUT"/
peers() { sed -E "s#^peers = .*#peers = [$1]#" "$CONFIG/$2.toml" > "$OUT/$2.toml"; }
# A Terra só vê o relay na rede interna do portátil A (sem rota para a LAN).
peers '"tcp://172.31.71.3:4556/relay"' earth
peers "\"tcp://172.31.71.2:4556/earth\", \"tcp://$LUA_LAN_IP:$LUA_DTN_PORT/moon\"" relay
peers "\"tcp://$TERRA_LAN_IP:$TERRA_DTN_PORT/relay\"" moon
grep -H '^peers' "$OUT"/*.toml
