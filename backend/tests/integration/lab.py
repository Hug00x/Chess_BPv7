"""Cliente dos dois jogadores e do laboratório para os testes de integração.

Fala só com as interfaces públicas: a API HTTP de cada aplicação, o
``infra/contact.sh`` (contactos emulados) e o ``/status/store`` do relay.
"""

from __future__ import annotations

import json
import os
import subprocess
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx

REPO_ROOT = Path(__file__).resolve().parents[3]
CONTACT_SCRIPT = REPO_ROOT / "infra" / "contact.sh"
COMPOSE_FILES = ("infra/compose.local.yml", "infra/compose.app.yml")
EARTH_URL = os.environ.get("EARTH_URL", "http://127.0.0.1:8001")
MOON_URL = os.environ.get("MOON_URL", "http://127.0.0.1:8002")
HTTP_TIMEOUT_S = 10.0
POLL_INTERVAL_S = 0.1
DEFAULT_WAIT_S = 15.0
COMMAND_TIMEOUT_S = 60.0


class LabUnavailable(RuntimeError):
    """O laboratório (BPAs + aplicações) não está a correr."""


@dataclass
class Player:
    name: str
    url: str

    def get(self, path: str, **params: Any) -> Any:
        response = httpx.get(self.url + path, params=params, timeout=HTTP_TIMEOUT_S)
        response.raise_for_status()
        return response.json()

    def post(self, path: str, body: dict[str, Any] | None = None) -> Any:
        response = httpx.post(self.url + path, json=body or {}, timeout=HTTP_TIMEOUT_S)
        response.raise_for_status()
        return response.json()

    def state(self) -> dict[str, Any]:
        return self.get("/api/state")

    def audit(self) -> dict[str, Any]:
        return self.get("/api/audit")

    def game(self) -> dict[str, Any]:
        return self.state()["game"] or {}

    def play(self, uci: str) -> dict[str, Any]:
        return self.post("/api/moves", {"uci": uci})

    def resend(self, message_key: str) -> dict[str, Any]:
        return self.post("/api/messages/resend", {"message_key": message_key})


EARTH = Player("earth", EARTH_URL)
MOON = Player("moon", MOON_URL)


def wait_until[T](probe: Callable[[], T | None], what: str, timeout_s: float = DEFAULT_WAIT_S) -> T:
    """Repete ``probe`` até devolver algo verdadeiro; falha com ``what`` se o tempo acabar."""
    deadline = time.monotonic() + timeout_s
    last: T | None = None
    while time.monotonic() < deadline:
        last = probe()
        if last:
            return last
        time.sleep(POLL_INTERVAL_S)
    raise AssertionError(f"Tempo esgotado ({timeout_s} s) à espera de: {what} (último: {last!r})")


def require_lab(*, hooks: bool = False) -> None:
    for player in (EARTH, MOON):
        try:
            config = player.get("/api/config")
            bpa = player.state()["bpa"]
        except httpx.HTTPError as error:
            raise LabUnavailable(f"{player.name} não responde em {player.url}: {error}") from error
        # O canal de envio abre-se no primeiro envio; o de receção fica sempre ligado.
        if not (bpa["receiver_connected"] and bpa["store_reachable"]):
            raise LabUnavailable(f"{player.name} sem ligação ao BPA local: {bpa}")
        if hooks and not config["test_hooks_enabled"]:
            raise LabUnavailable(f"{player.name} sem TEST_HOOKS=1 (necessário para T4b/T4c)")


def start_game() -> str:
    """Nova partida criada na Terra; espera que os dois lados a tenham ativa."""
    game_id = EARTH.post("/api/games")["game_id"]
    for player in (EARTH, MOON):
        wait_until(
            lambda player=player: (
                player.game().get("game_id") == game_id and player.game().get("status") == "active"
            ),
            f"partida {game_id} ativa em {player.name}",
        )
    return game_id


def wait_for_seq(player: Player, seq: int) -> dict[str, Any]:
    return wait_until(
        lambda: (game := player.game()).get("last_applied_seq", 0) >= seq and game,
        f"{player.name} aplicar seq {seq}",
    )


def wait_acknowledged(player: Player) -> dict[str, Any]:
    return wait_until(lambda: (audit := player.audit())["awaiting_ack"] == [] and audit, "ACK")


def contact(action: str, pair: str | None = None) -> None:
    """``open``/``close`` de um par, ou ``restore`` (abre os dois)."""
    run(["bash", str(CONTACT_SCRIPT), action, *([pair] if pair else [])])


def relay_store() -> list[str]:
    """IDs dos bundles guardados no relay (sem as lápides «Deleted» do dtn7-rs)."""
    output = run(
        [
            "docker",
            "compose",
            *(arg for path in COMPOSE_FILES for arg in ("-f", path)),
            "exec",
            "-T",
            "relay",
            "curl",
            "--silent",
            "http://127.0.0.1:3000/status/store",
        ]
    )
    return [entry.split()[0] for entry in json.loads(output) if "Deleted" not in entry]


def run(command: list[str]) -> str:
    result = subprocess.run(
        command,
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        timeout=COMMAND_TIMEOUT_S,
        check=False,
    )
    if result.returncode:
        raise AssertionError(f"{' '.join(command)} falhou: {result.stderr.strip()}")
    return result.stdout
