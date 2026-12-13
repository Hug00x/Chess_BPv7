"""Configuração do backend, lida de variáveis de ambiente.

Todos os valores por omissão estão aqui, com nome e unidade explícitos.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dtn_chess.protocol.colors import Color

DEFAULT_BPA_HTTP_URL = "http://127.0.0.1:3000"
DEFAULT_BPA_WS_URL = "ws://127.0.0.1:3000/ws"
DEFAULT_DATABASE_PATH = "/data/dtn-chess.sqlite3"
DEFAULT_APP_HOST = "0.0.0.0"
DEFAULT_APP_PORT = 8080

# Lifetime BPv7 por omissão para jogadas e ACKs: 5 minutos, em milissegundos.
DEFAULT_BUNDLE_LIFETIME_MS = 300_000
# Limites aceites na interface para o lifetime (1 s a 24 h).
MIN_BUNDLE_LIFETIME_MS = 1_000
MAX_BUNDLE_LIFETIME_MS = 86_400_000

# Tempo sem ACK após o qual a aplicação declara «timeout da aplicação».
# Não é uma expiração BPv7: a jogada continua pendente e pode ser reenviada.
DEFAULT_ACK_TIMEOUT_S = 30.0

# Intervalo de observação do armazenamento do BPA local (GET /status/store).
DEFAULT_STORE_POLL_INTERVAL_S = 0.25

TRUE_VALUES = frozenset({"1", "true", "yes", "on"})


class SettingsError(ValueError):
    """Configuração inválida ou em falta."""


@dataclass(frozen=True)
class Settings:
    """Parâmetros de um backend de jogador."""

    node_name: str
    local_eid: str
    remote_eid: str
    local_color: Color
    bpa_http_url: str
    bpa_ws_url: str
    database_path: Path
    bundle_lifetime_ms: int
    ack_timeout_s: float
    store_poll_interval_s: float
    app_host: str
    app_port: int
    static_dir: Path | None
    telemetry_url: str | None
    test_hooks_enabled: bool

    @classmethod
    def from_environment(cls, environ: dict[str, str] | None = None) -> Settings:
        env = os.environ if environ is None else environ
        static_dir = env.get("STATIC_DIR")
        lifetime_ms = int(env.get("BUNDLE_LIFETIME_MS", DEFAULT_BUNDLE_LIFETIME_MS))
        validate_lifetime(lifetime_ms)
        return cls(
            node_name=_required(env, "NODE_NAME"),
            local_eid=_required(env, "LOCAL_EID"),
            remote_eid=_required(env, "REMOTE_EID"),
            local_color=Color(_required(env, "PLAYER_COLOR")),
            bpa_http_url=env.get("BPA_HTTP_URL", DEFAULT_BPA_HTTP_URL),
            bpa_ws_url=env.get("BPA_WS_URL", DEFAULT_BPA_WS_URL),
            database_path=Path(env.get("DATABASE_PATH", DEFAULT_DATABASE_PATH)),
            bundle_lifetime_ms=lifetime_ms,
            ack_timeout_s=float(env.get("ACK_TIMEOUT_S", DEFAULT_ACK_TIMEOUT_S)),
            store_poll_interval_s=float(
                env.get("STORE_POLL_INTERVAL_S", DEFAULT_STORE_POLL_INTERVAL_S)
            ),
            app_host=env.get("APP_HOST", DEFAULT_APP_HOST),
            app_port=int(env.get("APP_PORT", DEFAULT_APP_PORT)),
            static_dir=Path(static_dir) if static_dir else None,
            telemetry_url=env.get("TELEMETRY_URL") or None,
            test_hooks_enabled=env.get("TEST_HOOKS", "").lower() in TRUE_VALUES,
        )


def validate_lifetime(lifetime_ms: int) -> None:
    if not MIN_BUNDLE_LIFETIME_MS <= lifetime_ms <= MAX_BUNDLE_LIFETIME_MS:
        raise SettingsError(
            f"Lifetime fora do intervalo [{MIN_BUNDLE_LIFETIME_MS}, "
            f"{MAX_BUNDLE_LIFETIME_MS}] ms: {lifetime_ms}"
        )


def _required(env: dict[str, str], name: str) -> str:
    value = env.get(name, "").strip()
    if not value:
        raise SettingsError(f"Variável de ambiente obrigatória em falta: {name}")
    return value
