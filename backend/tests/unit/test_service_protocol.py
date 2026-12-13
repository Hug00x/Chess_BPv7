"""Protocolo de aplicação entre dois serviços reais ligados por um transporte em memória.

Cobre os casos T4 de forma determinística: duplicados, ACK perdido, mensagens
fora de ordem, conflitos, partidas cruzadas e recuperação após falha do BPA.
"""

from __future__ import annotations

import pytest

from dtn_chess.bp.identity import BundleId
from dtn_chess.bp.ports import Delivery
from dtn_chess.game.errors import (
    GameNotConfirmedError,
    InvalidMoveError,
    NoCurrentGameError,
    NotYourTurnError,
)
from dtn_chess.game.model import (
    DeliveryState,
    EventKind,
    GameStatus,
    IncomingDecision,
    MessageKind,
    OutboxKey,
    RejectionReason,
    TransmissionReason,
)
from dtn_chess.game.view import GameView
from dtn_chess.monitoring.status import BpaStatus
from dtn_chess.protocol.colors import Color, color_for_seq
from dtn_chess.protocol.messages import MoveMessage, decode_message, encode_message
from dtn_chess.protocol.rules import INITIAL_FEN, ChessRules
from dtn_chess.storage.database import Database
from fakes import (
    ACK_TIMEOUT_S,
    DEFAULT_LIFETIME_MS,
    EARTH_EID,
    MOON_EID,
    FakeClock,
    InMemoryLink,
    Player,
    deliver,
    make_player,
    message_types,
)

pytestmark = pytest.mark.anyio

EN_PASSANT_AND_CASTLING = "e2e4 g8f6 e4e5 d7d5 e5d6 d8d6 g1f3 c8g4 f1e2 b8c6 e1g1 e8c8".split()
PROMOTION = "h2h4 g7g5 h4g5 h7h6 g5h6 f8g7 h6g7 g8f6 g7h8q".split()
FOOLS_MATE = "f2f3 e7e5 g2g4 d8h4".split()
MS_PER_S = 1_000


@pytest.fixture
def clock() -> FakeClock:
    return FakeClock()


@pytest.fixture
def link(clock: FakeClock) -> InMemoryLink:
    return InMemoryLink(clock)


@pytest.fixture
def earth(link: InMemoryLink, clock: FakeClock) -> Player:
    return make_player(link, clock, local_eid=EARTH_EID, remote_eid=MOON_EID, color=Color.WHITE)


@pytest.fixture
def moon(link: InMemoryLink, clock: FakeClock) -> Player:
    return make_player(link, clock, local_eid=MOON_EID, remote_eid=EARTH_EID, color=Color.BLACK)


async def start_confirmed_game(link: InMemoryLink, earth: Player, moon: Player) -> str:
    game = await earth.service.start_new_game()
    assert await deliver(link, moon) == [IncomingDecision.GAME_ACCEPTED]
    assert await deliver(link, earth) == [IncomingDecision.ACK_ACCEPTED]
    assert earth.game.status is GameStatus.ACTIVE
    return game.game_id


async def play_through(link: InMemoryLink, earth: Player, moon: Player, moves: list[str]) -> None:
    """Cada jogada é entregue e o respetivo ACK volta antes da jogada seguinte.

    Começa no lance seguinte ao último aplicado, por isso serve a meio da partida.
    """
    players = {Color.WHITE: (earth, moon), Color.BLACK: (moon, earth)}
    first_seq = earth.game.last_applied_seq + 1
    for offset, uci in enumerate(moves):
        mover, receiver = players[color_for_seq(first_seq + offset)]
        await mover.service.play_move(uci)
        assert await deliver(link, receiver) == [IncomingDecision.APPLIED]
        assert await deliver(link, mover) == [IncomingDecision.ACK_ACCEPTED]


def kinds(player: Player) -> list[EventKind]:
    return [event.kind for event in player.listener.events]


def last_rejection(player: Player) -> str:
    rejected = [e for e in player.listener.events if e.kind is EventKind.MESSAGE_REJECTED]
    return rejected[-1].detail["reason"]


# ----- partida e convergência ---------------------------------------------


async def test_new_game_handshake_confirms_only_after_remote_ack(link, earth, moon):
    game = await earth.service.start_new_game()
    assert earth.game.status is GameStatus.AWAITING_PEER
    with pytest.raises(GameNotConfirmedError):
        await earth.service.play_move("e2e4")

    assert message_types(link.in_flight) == ["new_game"]
    assert await deliver(link, moon) == [IncomingDecision.GAME_ACCEPTED]
    assert moon.game.game_id == game.game_id
    assert moon.game.status is GameStatus.ACTIVE
    assert earth.game.status is GameStatus.AWAITING_PEER

    assert await deliver(link, earth) == [IncomingDecision.ACK_ACCEPTED]
    assert earth.game.status is GameStatus.ACTIVE


@pytest.mark.parametrize(
    "moves", [EN_PASSANT_AND_CASTLING, PROMOTION], ids=["ep-roque", "promocao"]
)
async def test_full_game_converges_to_identical_fen(link, earth, moon, moves):
    game_id = await start_confirmed_game(link, earth, moon)
    await play_through(link, earth, moon, moves)

    assert earth.game.current_fen == moon.game.current_fen
    assert earth.game.last_applied_seq == moon.game.last_applied_seq == len(moves)
    local_moves = [m for m in earth.repository.moves(game_id) if m.player is Color.WHITE]
    assert all(move.delivery_state is DeliveryState.ACKED for move in local_moves)
    assert not link.in_flight


async def test_checkmate_finishes_game_on_both_sides(link, earth, moon):
    await start_confirmed_game(link, earth, moon)
    await play_through(link, earth, moon, FOOLS_MATE)
    for player in (earth, moon):
        assert player.game.status is GameStatus.FINISHED
        assert player.game.result == "0-1"
        assert player.game.termination == "checkmate"


# ----- T4a: duplicados ----------------------------------------------------


async def test_resent_move_is_applied_once_and_reacked(link, earth, moon):
    game_id = await start_confirmed_game(link, earth, moon)
    move = await earth.service.play_move("e2e4")
    key = OutboxKey(MessageKind.MOVE, move.move_id)
    await earth.service.resend(key)

    in_flight = link.take(MOON_EID)
    assert len(in_flight) == 2
    first, second = in_flight
    assert first.bundle_id != second.bundle_id, "cada tentativa é um bundle novo"
    assert first.payload == second.payload, "a mesma jogada lógica, byte a byte"

    assert await moon.service.handle_delivery(first) is IncomingDecision.APPLIED
    assert await moon.service.handle_delivery(second) is IncomingDecision.DUPLICATE_REACKED
    assert moon.service.repository.count_events(game_id, EventKind.MOVE_APPLIED) == 1
    assert moon.game.last_applied_seq == 1

    acks = link.take(EARTH_EID)
    assert message_types(acks) == ["ack", "ack"]
    assert await earth.service.handle_delivery(acks[0]) is IncomingDecision.ACK_ACCEPTED
    assert await earth.service.handle_delivery(acks[1]) is IncomingDecision.ACK_DUPLICATE

    transmissions = earth.repository.transmissions(key)
    assert [t.attempt for t in transmissions] == [1, 2]
    assert [t.reason for t in transmissions] == [
        TransmissionReason.INITIAL,
        TransmissionReason.MANUAL_RESEND,
    ]


async def test_same_bundle_delivered_twice_is_processed_once(link, earth, moon):
    await start_confirmed_game(link, earth, moon)
    await earth.service.play_move("e2e4")
    (bundle,) = link.take(MOON_EID)
    assert await moon.service.handle_delivery(bundle) is IncomingDecision.APPLIED
    assert await moon.service.handle_delivery(bundle) is IncomingDecision.BUNDLE_ALREADY_PROCESSED
    assert len(link.take(EARTH_EID)) == 1, "nenhum ACK extra para o mesmo bundle"


async def test_conflicting_content_for_same_seq_is_rejected_without_ack(link, earth, moon):
    game_id = await start_confirmed_game(link, earth, moon)
    await earth.service.play_move("e2e4")
    await deliver(link, moon)
    link.take(EARTH_EID)

    forged = MoveMessage.create(
        game_id=game_id, seq=1, move="d2d4", fen_before=INITIAL_FEN, fen_after=INITIAL_FEN
    )
    decision = await moon.service.handle_delivery(
        _delivery(EARTH_EID, MOON_EID, encode_message(forged), sequence=99)
    )
    assert decision is IncomingDecision.REJECTED
    assert last_rejection(moon) == RejectionReason.CONFLICT
    assert not link.take(EARTH_EID)
    assert moon.game.last_applied_seq == 1


# ----- T4b: ACK perdido ---------------------------------------------------


async def test_lost_ack_is_resolved_by_next_valid_move(link, earth, moon):
    game_id = await start_confirmed_game(link, earth, moon)
    move = await earth.service.play_move("e2e4")
    await deliver(link, moon)
    lost_ack = link.take(EARTH_EID)
    assert message_types(lost_ack) == ["ack"]

    assert earth.repository.find_move(game_id, 1).delivery_state is DeliveryState.AWAITING_ACK
    await moon.service.play_move("e7e5")
    assert await deliver(link, earth) == [IncomingDecision.APPLIED]

    confirmed = earth.repository.find_move(game_id, 1)
    assert confirmed.delivery_state is DeliveryState.IMPLICITLY_ACKED
    assert EventKind.IMPLICIT_ACK in kinds(earth)
    assert earth.game.current_fen == moon.game.current_fen

    # O ACK atrasado acaba por chegar: é idempotente.
    assert await earth.service.handle_delivery(lost_ack[0]) is IncomingDecision.ACK_DUPLICATE
    assert earth.repository.find_move(game_id, 1).move_id == move.move_id


async def test_test_hook_suppresses_exactly_one_ack(link, earth, moon):
    game_id = await start_confirmed_game(link, earth, moon)
    await moon.service.drop_next_ack()
    await earth.service.play_move("e2e4")
    assert await deliver(link, moon) == [IncomingDecision.APPLIED]
    assert not link.take(EARTH_EID), "o ACK foi suprimido pela instrumentação"
    assert EventKind.TEST_HOOK in kinds(moon)

    await moon.service.play_move("e7e5")
    assert await deliver(link, earth) == [IncomingDecision.APPLIED]
    first = earth.repository.find_move(game_id, 1)
    assert first.delivery_state is DeliveryState.IMPLICITLY_ACKED

    await earth.service.play_move("g1f3")
    assert await deliver(link, moon) == [IncomingDecision.ACK_ACCEPTED, IncomingDecision.APPLIED]
    assert message_types(link.take(EARTH_EID)) == ["ack"], "o ACK seguinte já não é suprimido"


# ----- T4c: fora de ordem -------------------------------------------------


async def test_future_sequence_is_rejected_then_correct_order_converges(link, earth, moon):
    game_id = await start_confirmed_game(link, earth, moon)
    future = MoveMessage.create(
        game_id=game_id, seq=3, move="g1f3", fen_before=INITIAL_FEN, fen_after=INITIAL_FEN
    )
    await earth.service.send_raw(encode_message(future))
    await earth.service.play_move("e2e4")

    decisions = await deliver(link, moon)
    assert decisions == [IncomingDecision.REJECTED, IncomingDecision.APPLIED]
    rejected = [e for e in moon.listener.events if e.kind is EventKind.MESSAGE_REJECTED][-1]
    assert rejected.detail["reason"] == RejectionReason.FUTURE_SEQ
    assert rejected.detail["expected_seq"] == 1
    await deliver(link, earth)

    await play_through(link, earth, moon, ["e7e5", "g1f3"])
    assert earth.game.current_fen == moon.game.current_fen
    assert moon.game.last_applied_seq == 3


async def test_reordered_bundles_from_resend_are_deduplicated(link, earth, moon):
    """Reenvio chega antes do original: aplica uma vez, o original vira duplicado."""
    game_id = await start_confirmed_game(link, earth, moon)
    move = await earth.service.play_move("e2e4")
    await earth.service.resend(OutboxKey(MessageKind.MOVE, move.move_id))
    original, resent = link.take(MOON_EID)
    assert await moon.service.handle_delivery(resent) is IncomingDecision.APPLIED
    assert await moon.service.handle_delivery(original) is IncomingDecision.DUPLICATE_REACKED
    applied = moon.repository.find_move(game_id, 1)
    assert applied.applied_from_bid == str(resent.bundle_id)


# ----- validação da origem e da partida -------------------------------------


async def test_message_from_unexpected_source_is_rejected(link, earth, moon):
    game_id = await start_confirmed_game(link, earth, moon)
    message = MoveMessage.create(
        game_id=game_id, seq=1, move="e2e4", fen_before=INITIAL_FEN, fen_after=INITIAL_FEN
    )
    decision = await moon.service.handle_delivery(
        _delivery("dtn://intruder/chess", MOON_EID, encode_message(message), sequence=7)
    )
    assert decision is IncomingDecision.REJECTED
    assert last_rejection(moon) == RejectionReason.WRONG_SOURCE


async def test_malformed_payload_is_rejected_and_logged(link, earth, moon):
    await start_confirmed_game(link, earth, moon)
    decision = await moon.service.handle_delivery(
        _delivery(EARTH_EID, MOON_EID, b'{"type":"move"}', sequence=8)
    )
    assert decision is IncomingDecision.REJECTED
    assert last_rejection(moon) == RejectionReason.MALFORMED_PAYLOAD


async def test_illegal_move_and_wrong_fen_are_rejected(link, earth, moon):
    game_id = await start_confirmed_game(link, earth, moon)
    illegal = MoveMessage.create(
        game_id=game_id, seq=1, move="e2e5", fen_before=INITIAL_FEN, fen_after=INITIAL_FEN
    )
    assert (
        await moon.service.handle_delivery(
            _delivery(EARTH_EID, MOON_EID, encode_message(illegal), sequence=1)
        )
        is IncomingDecision.REJECTED
    )
    assert last_rejection(moon) == RejectionReason.ILLEGAL_MOVE

    lying = MoveMessage.create(
        game_id=game_id, seq=1, move="e2e4", fen_before=INITIAL_FEN, fen_after=INITIAL_FEN
    )
    assert (
        await moon.service.handle_delivery(
            _delivery(EARTH_EID, MOON_EID, encode_message(lying), sequence=2)
        )
        is IncomingDecision.REJECTED
    )
    assert last_rejection(moon) == RejectionReason.FEN_AFTER_MISMATCH
    assert moon.game.last_applied_seq == 0


async def test_move_for_unknown_or_old_game_is_rejected(link, earth, moon):
    old_game = await start_confirmed_game(link, earth, moon)
    await earth.service.play_move("e2e4")
    stale_bundle = link.take(MOON_EID)
    await start_confirmed_game(link, earth, moon)

    assert await deliver_list(moon, stale_bundle) == [IncomingDecision.REJECTED]
    assert last_rejection(moon) == RejectionReason.STALE_GAME

    unknown = MoveMessage.create(
        game_id="g-desconhecido", seq=1, move="e2e4", fen_before=INITIAL_FEN, fen_after=INITIAL_FEN
    )
    assert (
        await moon.service.handle_delivery(
            _delivery(EARTH_EID, MOON_EID, encode_message(unknown), sequence=5)
        )
        is IncomingDecision.REJECTED
    )
    assert last_rejection(moon) == RejectionReason.UNKNOWN_GAME
    assert moon.repository.find_game(old_game).status is GameStatus.SUPERSEDED


async def test_ack_with_wrong_fen_does_not_clear_pending_move(link, earth, moon):
    game_id = await start_confirmed_game(link, earth, moon)
    move = await earth.service.play_move("e2e4")
    await deliver(link, moon)
    (ack,) = link.take(EARTH_EID)
    wrong_fen = decode_message(ack.payload).model_copy(update={"fen_applied": INITIAL_FEN})
    tampered = Delivery(
        bundle_id=ack.bundle_id,
        source=ack.source,
        destination=ack.destination,
        lifetime_ms=ack.lifetime_ms,
        payload=encode_message(wrong_fen),
        cbor=ack.cbor,
    )
    assert await earth.service.handle_delivery(tampered) is IncomingDecision.REJECTED
    assert last_rejection(earth) == RejectionReason.ACK_FEN_MISMATCH
    assert earth.repository.find_move(game_id, 1).delivery_state is DeliveryState.AWAITING_ACK
    assert move.move_id == f"{game_id}:1"


# ----- comandos locais ----------------------------------------------------


async def test_local_commands_respect_turn_and_legality(link, earth, moon):
    with pytest.raises(NoCurrentGameError):
        await earth.service.play_move("e2e4")
    await start_confirmed_game(link, earth, moon)
    with pytest.raises(NotYourTurnError):
        await moon.service.play_move("e7e5")
    with pytest.raises(InvalidMoveError):
        await earth.service.play_move("e2e5")
    await earth.service.play_move("e2e4")
    with pytest.raises(NotYourTurnError):
        await earth.service.play_move("d2d4")


# ----- partidas novas cruzadas --------------------------------------------


async def test_crossing_new_games_converge_to_the_most_recent(link, clock, earth, moon):
    first = await earth.service.start_new_game()
    clock.advance(1)
    second = await moon.service.start_new_game()
    to_moon, to_earth = link.take(MOON_EID), link.take(EARTH_EID)

    assert await deliver_list(moon, to_moon) == [IncomingDecision.REJECTED]
    assert last_rejection(moon) == RejectionReason.OLDER_THAN_CURRENT_GAME
    assert await deliver_list(earth, to_earth) == [IncomingDecision.GAME_ACCEPTED]
    assert await deliver(link, moon) == [IncomingDecision.ACK_ACCEPTED]

    assert earth.game.game_id == moon.game.game_id == second.game_id
    assert earth.repository.find_game(first.game_id).status is GameStatus.SUPERSEDED
    assert earth.game.status is GameStatus.ACTIVE and moon.game.status is GameStatus.ACTIVE


async def test_new_game_wins_even_when_local_clock_lags_peer(link, clock, earth):
    """Dois portáteis: o relógio da Lua está adiantado em relação ao da Terra."""
    skew_ms = 10 * MS_PER_S
    moon_clock = FakeClock(clock.now_ms() + skew_ms)
    moon = make_player(
        link, moon_clock, local_eid=MOON_EID, remote_eid=EARTH_EID, color=Color.BLACK
    )
    moon_game = await moon.service.start_new_game()
    assert await deliver(link, earth) == [IncomingDecision.GAME_ACCEPTED]
    assert await deliver(link, moon) == [IncomingDecision.ACK_ACCEPTED]

    earth_game = await earth.service.start_new_game()
    assert earth_game.created_ms > moon_game.created_ms
    assert await deliver(link, moon) == [IncomingDecision.GAME_ACCEPTED]
    assert moon.game.game_id == earth_game.game_id


async def test_first_move_before_new_game_ack_confirms_game(link, earth, moon):
    """As pretas iniciam; a primeira jogada das brancas chega antes do ACK."""
    await moon.service.start_new_game()
    await deliver(link, earth)
    (ack,) = link.take(MOON_EID)
    await earth.service.play_move("e2e4")
    assert await deliver(link, moon) == [IncomingDecision.APPLIED]
    assert moon.game.status is GameStatus.ACTIVE
    assert await moon.service.handle_delivery(ack) is IncomingDecision.ACK_DUPLICATE


async def test_duplicate_new_game_is_reacked(link, earth, moon):
    game = await earth.service.start_new_game()
    await earth.service.resend(OutboxKey(MessageKind.NEW_GAME, game.game_id))
    assert await deliver(link, moon) == [
        IncomingDecision.GAME_ACCEPTED,
        IncomingDecision.GAME_DUPLICATE_REACKED,
    ]
    assert await deliver(link, earth) == [
        IncomingDecision.ACK_ACCEPTED,
        IncomingDecision.ACK_DUPLICATE,
    ]


# ----- falhas do BPA, timeouts e lifetime ----------------------------------


async def test_move_persists_when_bpa_is_down_and_is_recovered_later(link, earth, moon):
    game_id = await start_confirmed_game(link, earth, moon)
    link.available = False
    move = await earth.service.play_move("e2e4")
    assert EventKind.BUNDLE_SUBMIT_FAILED in kinds(earth)
    assert earth.game.last_applied_seq == 1, "sem rollback unilateral"
    assert not earth.repository.transmissions(OutboxKey(MessageKind.MOVE, move.move_id))

    link.available = True
    assert await earth.service.recover_outbox() == 1
    (transmission,) = earth.repository.transmissions(OutboxKey(MessageKind.MOVE, move.move_id))
    assert transmission.reason is TransmissionReason.RECOVERY
    assert await deliver(link, moon) == [IncomingDecision.APPLIED]
    assert moon.repository.find_move(game_id, 1).move_id == move.move_id


async def test_ack_timeout_is_reported_once_per_attempt_without_changing_state(
    link, clock, earth, moon
):
    game_id = await start_confirmed_game(link, earth, moon)
    move = await earth.service.play_move("e2e4")
    link.take(MOON_EID)
    clock.advance(int(ACK_TIMEOUT_S * MS_PER_S) - 1)
    await earth.service.check_ack_timeouts()
    assert EventKind.ACK_TIMEOUT not in kinds(earth)

    clock.advance(1)
    await earth.service.check_ack_timeouts()
    await earth.service.check_ack_timeouts()
    assert kinds(earth).count(EventKind.ACK_TIMEOUT) == 1
    assert earth.repository.find_move(game_id, 1).delivery_state is DeliveryState.AWAITING_ACK

    await earth.service.resend(OutboxKey(MessageKind.MOVE, move.move_id))
    clock.advance(int(ACK_TIMEOUT_S * MS_PER_S))
    await earth.service.check_ack_timeouts()
    assert kinds(earth).count(EventKind.ACK_TIMEOUT) == 2


async def test_pending_view_infers_elapsed_lifetime_and_resend_recovers(link, clock, earth, moon):
    """T3 no protocolo: o bundle original perde-se (expira); o reenvio entrega uma vez."""
    game_id = await start_confirmed_game(link, earth, moon)
    move = await earth.service.play_move("e2e4")
    link.take(MOON_EID)  # o BPA descartou o bundle por lifetime esgotado
    clock.advance(DEFAULT_LIFETIME_MS)

    view = GameView(
        service=earth.service,
        rules=ChessRules(),
        status=BpaStatus(),
        clock=clock,
        node_name="earth",
        telemetry_url=None,
        test_hooks_enabled=False,
    )
    (pending,) = view.snapshot()["pending"]
    assert pending["all_lifetimes_elapsed"] is True
    assert pending["ack_timed_out"] is True

    await earth.service.resend(OutboxKey(MessageKind.MOVE, move.move_id))
    assert await deliver(link, moon) == [IncomingDecision.APPLIED]
    assert await deliver(link, earth) == [IncomingDecision.ACK_ACCEPTED]
    assert view.audit(game_id)["applications_per_move"] == {move.move_id: 1}
    assert earth.game.current_fen == moon.game.current_fen


async def test_failed_transaction_leaves_no_state_and_publishes_nothing(
    link, earth, moon, monkeypatch
):
    game_id = await start_confirmed_game(link, earth, moon)
    published_before = len(earth.listener.events)

    def broken_put_outbox(*args, **kwargs):
        raise RuntimeError("falha simulada a meio da transação")

    monkeypatch.setattr(earth.repository, "put_outbox", broken_put_outbox)
    with pytest.raises(RuntimeError):
        await earth.service.play_move("e2e4")

    assert earth.game.last_applied_seq == 0
    assert earth.repository.moves(game_id) == []
    assert len(earth.listener.events) == published_before
    assert not link.in_flight


async def test_state_survives_restart_from_sqlite_file(link, clock, tmp_path):
    path = tmp_path / "earth.sqlite3"
    earth = make_player(
        link,
        clock,
        local_eid=EARTH_EID,
        remote_eid=MOON_EID,
        color=Color.WHITE,
        database=Database(path),
    )
    moon = make_player(link, clock, local_eid=MOON_EID, remote_eid=EARTH_EID, color=Color.BLACK)
    game_id = await start_confirmed_game(link, earth, moon)
    await earth.service.play_move("e2e4")
    expected_fen = earth.game.current_fen
    earth.repository.database.close()

    restarted = make_player(
        link,
        clock,
        local_eid=EARTH_EID,
        remote_eid=MOON_EID,
        color=Color.WHITE,
        database=Database(path),
    )
    assert restarted.game.game_id == game_id
    assert restarted.game.current_fen == expected_fen
    assert restarted.repository.find_move(game_id, 1).delivery_state is DeliveryState.AWAITING_ACK
    assert await deliver(link, moon) == [IncomingDecision.APPLIED]
    assert await deliver(link, restarted) == [IncomingDecision.ACK_ACCEPTED]


# ----- apoio --------------------------------------------------------------


async def deliver_list(player: Player, deliveries: list[Delivery]) -> list[IncomingDecision]:
    return [await player.service.handle_delivery(item) for item in deliveries]


def _delivery(source: str, destination: str, payload: bytes, *, sequence: int) -> Delivery:
    return Delivery(
        bundle_id=BundleId(source, 1_000 + sequence, sequence),
        source=source,
        destination=destination,
        lifetime_ms=DEFAULT_LIFETIME_MS,
        payload=payload,
        cbor=b"\x9f\xff",
    )
