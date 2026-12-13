"""Testes de ponta a ponta: duas aplicações, três BPAs dtn7-rs reais e contactos iptables.

Correr com o laboratório em execução (ver docs/execucao.md):

    TEST_HOOKS=1 docker compose -f infra/compose.local.yml -f infra/compose.app.yml up -d
    uv run --project backend pytest -m integration backend/tests/integration

Cada teste começa uma partida nova; nada aqui fala com o BPA diretamente além
de ler o armazenamento do relay. As jogadas viajam sempre em bundles BPv7.
"""

from __future__ import annotations

import time
from collections.abc import Iterator

import chess
import pytest

from lab import (
    EARTH,
    MOON,
    LabUnavailable,
    contact,
    relay_store,
    require_lab,
    start_game,
    wait_acknowledged,
    wait_for_seq,
    wait_until,
)

pytestmark = pytest.mark.integration

ITALIAN_WITH_CASTLING = [
    "e2e4", "e7e5", "g1f3", "b8c6", "f1c4", "g8f6",
    "d2d4", "e5d4", "e1g1", "f6e4", "f1e1", "d7d5",
]  # fmt: skip
HOLD_WITHOUT_CONTACT_S = 5.0


@pytest.fixture(autouse=True)
def _lab_with_open_contacts(request: pytest.FixtureRequest) -> Iterator[None]:
    try:
        require_lab(hooks=request.node.get_closest_marker("hooks") is not None)
    except LabUnavailable as error:
        pytest.skip(str(error))
    contact("restore")
    yield
    contact("restore")


def test_full_game_reaches_the_same_position_on_both_sides() -> None:
    game_id = start_game()
    reference = chess.Board()

    for seq, uci in enumerate(ITALIAN_WITH_CASTLING, start=1):
        player, opponent = (EARTH, MOON) if seq % 2 else (MOON, EARTH)
        wait_until(lambda player=player: player.game().get("can_move"), f"vez de {player.name}")
        player.play(uci)
        wait_for_seq(opponent, seq)
        reference.push_uci(uci)

    for player in (EARTH, MOON):
        audit = wait_acknowledged(player)
        assert audit["game_id"] == game_id
        assert audit["fen"] == reference.fen()
        assert set(audit["applications_per_move"].values()) == {1}
        assert audit["duplicates_detected"] == 0
        assert audit["rejections"] == {}


def test_resent_move_is_a_duplicate_applied_once_and_acknowledged_again() -> None:
    game_id = start_game()
    EARTH.play("e2e4")
    wait_for_seq(MOON, 1)
    wait_acknowledged(EARTH)

    resent = EARTH.resend(f"move:{game_id}:1")

    assert resent["submitted"] and resent["attempt"] == 2
    audit = wait_until(lambda: (a := MOON.audit())["duplicates_detected"] == 1 and a, "duplicado")
    assert audit["applications_per_move"] == {f"{game_id}:1": 1}
    assert audit["last_applied_seq"] == 1
    reacked = wait_until(
        lambda: [r for r in EARTH.audit()["receptions"] if r["decision"] == "ack_duplicate"],
        "ACK repetido na Terra",
    )
    assert len(reacked) == 1


@pytest.mark.hooks
def test_lost_ack_is_recovered_by_resending_the_move() -> None:
    game_id = start_game()
    MOON.post("/api/test/drop-next-ack")

    EARTH.play("d2d4")
    wait_for_seq(MOON, 1)
    time.sleep(1.0)  # o ACK teria chegado neste tempo: foi descartado na Lua
    assert EARTH.audit()["awaiting_ack"] == [f"{game_id}:1"]

    EARTH.resend(f"move:{game_id}:1")

    wait_acknowledged(EARTH)
    moon = MOON.audit()
    assert moon["applications_per_move"] == {f"{game_id}:1": 1}
    assert moon["duplicates_detected"] == 1
    assert EARTH.audit()["fen"] == moon["fen"]


@pytest.mark.hooks
def test_move_from_the_future_is_rejected_without_touching_the_board() -> None:
    game_id = start_game()
    start = chess.Board().fen()
    future = {
        "schema_version": 1,
        "type": "move",
        "game_id": game_id,
        "move_id": f"{game_id}:3",
        "seq": 3,
        "player": "white",
        "move": "e2e4",
        "fen_before": start,
        "fen_after": start,
    }

    EARTH.post("/api/test/send-raw", {"payload": future})

    wait_until(lambda: MOON.audit()["rejections"] == {"future_seq": 1}, "rejeição FUTURE_SEQ")
    assert MOON.game()["fen"] == start
    EARTH.play("e2e4")  # a sequência normal continua a funcionar
    assert wait_for_seq(MOON, 1)["fen"] == EARTH.game()["fen"]


def test_move_waits_at_the_relay_while_the_moon_is_out_of_contact() -> None:
    game_id = start_game()
    contact("close", "sat-moon")

    move = EARTH.play("c2c4")

    stored = wait_until(
        lambda: [bundle for bundle in relay_store() if bundle.startswith("dtn://earth/chess-")],
        "bundle no relay",
    )
    time.sleep(HOLD_WITHOUT_CONTACT_S)
    assert MOON.game()["last_applied_seq"] == 0
    assert EARTH.audit()["awaiting_ack"] == [move["move_id"]]

    contact("open", "sat-moon")

    assert wait_for_seq(MOON, 1)["fen"] == move["fen"]
    wait_acknowledged(EARTH)
    assert stored[0] not in relay_store()
    assert MOON.audit()["receptions"][-1]["reference"] == f"{game_id}:1"
