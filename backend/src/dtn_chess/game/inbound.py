"""Decisão sobre cada mensagem entregue pelo BPA local.

Corre dentro de uma transação aberta pelo serviço: aplicar a jogada, marcar a
deduplicação e preparar o ACK acontecem juntos ou não acontecem. O envio do ACK
(E/S de rede) é feito pelo serviço depois do commit.

Regras de sequência (``n`` = último meio-lance aplicado):

- ``seq <= n``: duplicado se coincidir com a jogada remota gravada (repete o ACK),
  conflito caso contrário (rejeita, sem ACK);
- ``seq == n + 1``: candidata; valida turno, FEN antes, legalidade e FEN depois;
- ``seq > n + 1``: futura; rejeita e regista. A recuperação faz-se por reenvio.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from dtn_chess.game.clock import Clock
from dtn_chess.game.journal import Journal
from dtn_chess.game.model import (
    DeliveryState,
    EventKind,
    GameStatus,
    IncomingDecision,
    MessageKind,
    MoveOrigin,
    OutboxKey,
    RejectionReason,
)
from dtn_chess.protocol.colors import Color
from dtn_chess.protocol.messages import (
    AckMessage,
    AckSubject,
    MoveMessage,
    NewGameMessage,
    content_digest,
    encode_message,
)
from dtn_chess.protocol.rules import (
    INITIAL_FEN,
    AppliedMove,
    ChessRules,
    GameOutcome,
    IllegalMoveError,
)
from dtn_chess.storage.repository import GameRecord, GameRepository, MoveRecord


@dataclass(frozen=True)
class PlayerIdentity:
    local_eid: str
    remote_eid: str
    local_color: Color

    @property
    def remote_color(self) -> Color:
        return self.local_color.opponent

    def eid_for(self, color: Color) -> str:
        return self.local_eid if color is self.local_color else self.remote_eid


@dataclass(frozen=True)
class InboundOutcome:
    decision: IncomingDecision
    game_id: str | None
    reason: RejectionReason | None = None
    detail: dict[str, Any] = field(default_factory=dict)
    ack_key: OutboxKey | None = None
    """ACK a transmitir depois do commit (novo ou repetido)."""

    @classmethod
    def rejected(
        cls, reason: RejectionReason, game_id: str | None, **detail: Any
    ) -> InboundOutcome:
        return cls(IncomingDecision.REJECTED, game_id, reason=reason, detail=detail)


class InboundProcessor:
    def __init__(
        self,
        repository: GameRepository,
        rules: ChessRules,
        identity: PlayerIdentity,
        journal: Journal,
        clock: Clock,
    ) -> None:
        self._repo = repository
        self._rules = rules
        self._identity = identity
        self._journal = journal
        self._clock = clock

    # ----- new_game -------------------------------------------------------

    def on_new_game(self, message: NewGameMessage) -> InboundOutcome:
        game_id = message.game_id
        if message.white_eid != self._identity.eid_for(
            Color.WHITE
        ) or message.black_eid != self._identity.eid_for(Color.BLACK):
            return InboundOutcome.rejected(
                RejectionReason.PLAYER_MISMATCH,
                game_id,
                white_eid=message.white_eid,
                black_eid=message.black_eid,
            )
        if message.initial_fen != INITIAL_FEN:
            return InboundOutcome.rejected(
                RejectionReason.UNSUPPORTED_POSITION, game_id, initial_fen=message.initial_fen
            )

        existing = self._repo.find_game(game_id)
        if existing is not None:
            return self._repeated_new_game(message, existing)

        current = self._repo.current_game()
        if current is not None and (message.created_ms, game_id) <= current.ordering_key:
            return InboundOutcome.rejected(
                RejectionReason.OLDER_THAN_CURRENT_GAME,
                game_id,
                current_game_id=current.game_id,
            )

        now = self._clock.now_ms()
        self._repo.insert_current_game(
            game_id=game_id,
            created_ms=message.created_ms,
            initiator_eid=self._identity.remote_eid,
            white_eid=message.white_eid,
            black_eid=message.black_eid,
            initial_fen=message.initial_fen,
            status=GameStatus.ACTIVE,
            confirmed_ms=now,
        )
        if current is not None and current.status in (GameStatus.ACTIVE, GameStatus.AWAITING_PEER):
            self._journal.record(
                EventKind.GAME_SUPERSEDED, game_id=current.game_id, superseded_by=game_id
            )
        ack_key = OutboxKey(MessageKind.ACK_NEW_GAME, game_id)
        self._repo.put_outbox(
            ack_key, game_id, encode_message(AckMessage.for_new_game(message)), now
        )
        self._journal.record(
            EventKind.GAME_ACCEPTED,
            game_id=game_id,
            initiator=self._identity.remote_eid,
            color=self._identity.local_color.value,
        )
        return InboundOutcome(IncomingDecision.GAME_ACCEPTED, game_id, ack_key=ack_key)

    def _repeated_new_game(self, message: NewGameMessage, existing: GameRecord) -> InboundOutcome:
        same_content = (
            existing.initiator_eid == self._identity.remote_eid
            and existing.created_ms == message.created_ms
            and existing.white_eid == message.white_eid
            and existing.black_eid == message.black_eid
            and existing.initial_fen == message.initial_fen
        )
        if not same_content:
            return InboundOutcome.rejected(RejectionReason.CONFLICT, message.game_id)
        if not existing.is_current:
            return InboundOutcome.rejected(RejectionReason.STALE_GAME, message.game_id)
        self._journal.record(
            EventKind.DUPLICATE_DETECTED, game_id=message.game_id, message_type="new_game"
        )
        return InboundOutcome(
            IncomingDecision.GAME_DUPLICATE_REACKED,
            message.game_id,
            ack_key=OutboxKey(MessageKind.ACK_NEW_GAME, message.game_id),
        )

    # ----- move -----------------------------------------------------------

    def on_move(self, message: MoveMessage, bundle_id: str) -> InboundOutcome:
        game = self._target_game(message)
        if isinstance(game, InboundOutcome):
            return game
        existing = self._repo.find_move(game.game_id, message.seq)
        if existing is not None:
            return self._repeated_move(message, existing)
        out_of_order = self._reject_out_of_order(game, message)
        if out_of_order is not None:
            return out_of_order
        applied = self._validate_against_position(game, message)
        if isinstance(applied, InboundOutcome):
            return applied
        return self._apply_remote_move(game, message, applied.san, bundle_id, applied.outcome)

    def _target_game(self, message: MoveMessage) -> GameRecord | InboundOutcome:
        """A jogada tem de ser da partida atual e vir da cor do adversário."""
        game = self._repo.current_game()
        if game is None or game.game_id != message.game_id:
            known = self._repo.find_game(message.game_id) is not None
            reason = RejectionReason.STALE_GAME if known else RejectionReason.UNKNOWN_GAME
            return InboundOutcome.rejected(reason, message.game_id, move_id=message.move_id)
        if message.player is not self._identity.remote_color:
            return InboundOutcome.rejected(
                RejectionReason.PLAYER_MISMATCH, game.game_id, player=message.player.value
            )
        return game

    @staticmethod
    def _reject_out_of_order(game: GameRecord, message: MoveMessage) -> InboundOutcome | None:
        """Sem jogada gravada para ``seq``, só a seguinte (n + 1) é candidata.

        ``seq < n + 1`` sem registo é impossível (moves cobre 1..n), pelo que um
        número diferente do esperado só pode ser uma jogada do futuro.
        """
        expected_seq = game.last_applied_seq + 1
        if message.seq == expected_seq:
            return None
        return InboundOutcome.rejected(
            RejectionReason.FUTURE_SEQ,
            game.game_id,
            move_id=message.move_id,
            seq=message.seq,
            expected_seq=expected_seq,
        )

    def _validate_against_position(
        self, game: GameRecord, message: MoveMessage
    ) -> AppliedMove | InboundOutcome:
        """Turno, FEN antes, legalidade e FEN depois, por esta ordem."""
        if game.status is GameStatus.FINISHED:
            return InboundOutcome.rejected(RejectionReason.GAME_FINISHED, game.game_id)
        if self._rules.side_to_move(game.current_fen) is not message.player:
            return InboundOutcome.rejected(
                RejectionReason.WRONG_TURN, game.game_id, seq=message.seq
            )
        if message.fen_before != game.current_fen:
            return InboundOutcome.rejected(
                RejectionReason.FEN_BEFORE_MISMATCH,
                game.game_id,
                move_id=message.move_id,
                local_fen=game.current_fen,
                received_fen_before=message.fen_before,
            )
        try:
            applied = self._rules.apply(game.current_fen, message.move)
        except IllegalMoveError as error:
            return InboundOutcome.rejected(
                RejectionReason.ILLEGAL_MOVE,
                game.game_id,
                move_id=message.move_id,
                error=str(error),
            )
        if applied.fen_after != message.fen_after:
            return InboundOutcome.rejected(
                RejectionReason.FEN_AFTER_MISMATCH,
                game.game_id,
                move_id=message.move_id,
                computed_fen_after=applied.fen_after,
                received_fen_after=message.fen_after,
            )
        return applied

    def _repeated_move(self, message: MoveMessage, existing: MoveRecord) -> InboundOutcome:
        if existing.origin is MoveOrigin.REMOTE and existing.content_sha256 == content_digest(
            message
        ):
            self._journal.record(
                EventKind.DUPLICATE_DETECTED,
                game_id=message.game_id,
                reference=message.move_id,
                message_type="move",
                seq=message.seq,
            )
            return InboundOutcome(
                IncomingDecision.DUPLICATE_REACKED,
                message.game_id,
                detail={"seq": message.seq},
                ack_key=OutboxKey(MessageKind.ACK_MOVE, message.move_id),
            )
        return InboundOutcome.rejected(
            RejectionReason.CONFLICT,
            message.game_id,
            move_id=message.move_id,
            seq=message.seq,
            stored_origin=existing.origin.value,
            stored_uci=existing.uci,
            received_uci=message.move,
        )

    def _apply_remote_move(
        self,
        game: GameRecord,
        message: MoveMessage,
        san: str,
        bundle_id: str,
        outcome: GameOutcome | None,
    ) -> InboundOutcome:
        now = self._clock.now_ms()
        if game.status is GameStatus.AWAITING_PEER:
            # Uma jogada válida do adversário para esta partida prova que a aceitou.
            self._repo.confirm_game(game.game_id, now)
            self._journal.record(EventKind.GAME_CONFIRMED, game_id=game.game_id, via="move")
        self._repo.insert_move(
            MoveRecord(
                game_id=game.game_id,
                seq=message.seq,
                move_id=message.move_id,
                origin=MoveOrigin.REMOTE,
                player=message.player,
                uci=message.move,
                san=san,
                fen_before=message.fen_before,
                fen_after=message.fen_after,
                content_sha256=content_digest(message),
                applied_ms=now,
                applied_from_bid=bundle_id,
                delivery_state=None,
                acked_ms=None,
            )
        )
        self._repo.advance_game(
            game.game_id,
            seq=message.seq,
            fen=message.fen_after,
            result=outcome.result if outcome else None,
            termination=outcome.termination if outcome else None,
        )
        self._confirm_previous_local_move(game.game_id, message.seq, now)
        ack_key = OutboxKey(MessageKind.ACK_MOVE, message.move_id)
        self._repo.put_outbox(
            ack_key, game.game_id, encode_message(AckMessage.for_move(message)), now
        )
        self._journal.record(
            EventKind.MOVE_APPLIED,
            game_id=game.game_id,
            reference=message.move_id,
            bundle_id=bundle_id,
            seq=message.seq,
            uci=message.move,
            san=san,
            fen_after=message.fen_after,
        )
        if outcome:
            self._journal.record(
                EventKind.GAME_FINISHED,
                game_id=game.game_id,
                result=outcome.result,
                termination=outcome.termination,
            )
        return InboundOutcome(
            IncomingDecision.APPLIED, game.game_id, detail={"seq": message.seq}, ack_key=ack_key
        )

    def _confirm_previous_local_move(self, game_id: str, remote_seq: int, now: int) -> None:
        previous_seq = remote_seq - 1
        if previous_seq < 1:
            return
        if self._repo.set_delivery_state(
            game_id, previous_seq, DeliveryState.IMPLICITLY_ACKED, now
        ):
            previous = self._repo.find_move(game_id, previous_seq)
            self._journal.record(
                EventKind.IMPLICIT_ACK,
                game_id=game_id,
                reference=previous.move_id if previous else None,
                seq=previous_seq,
                confirmed_by_seq=remote_seq,
            )

    # ----- ack ------------------------------------------------------------

    def on_ack(self, message: AckMessage) -> InboundOutcome:
        game = self._repo.find_game(message.game_id)
        if game is None:
            return InboundOutcome.rejected(RejectionReason.UNKNOWN_GAME, message.game_id)
        if message.subject is AckSubject.NEW_GAME:
            return self._ack_new_game(message, game)
        return self._ack_move(message, game)

    def _ack_new_game(self, message: AckMessage, game: GameRecord) -> InboundOutcome:
        if game.initiator_eid != self._identity.local_eid:
            return InboundOutcome.rejected(RejectionReason.ACK_UNKNOWN_REFERENCE, game.game_id)
        if message.fen_applied != game.initial_fen:
            return InboundOutcome.rejected(RejectionReason.ACK_FEN_MISMATCH, game.game_id)
        if game.status is not GameStatus.AWAITING_PEER:
            self._journal.record(EventKind.ACK_DUPLICATE, game_id=game.game_id, subject="new_game")
            return InboundOutcome(IncomingDecision.ACK_DUPLICATE, game.game_id)
        now = self._clock.now_ms()
        self._repo.confirm_game(game.game_id, now)
        self._journal.record(EventKind.ACK_RECEIVED, game_id=game.game_id, subject="new_game")
        self._journal.record(EventKind.GAME_CONFIRMED, game_id=game.game_id, via="ack")
        return InboundOutcome(IncomingDecision.ACK_ACCEPTED, game.game_id)

    def _ack_move(self, message: AckMessage, game: GameRecord) -> InboundOutcome:
        move = self._repo.find_move(game.game_id, message.seq)
        if move is None or move.origin is not MoveOrigin.LOCAL or move.move_id != message.move_id:
            return InboundOutcome.rejected(
                RejectionReason.ACK_UNKNOWN_REFERENCE, game.game_id, move_id=message.move_id
            )
        if message.fen_applied != move.fen_after:
            return InboundOutcome.rejected(
                RejectionReason.ACK_FEN_MISMATCH,
                game.game_id,
                move_id=message.move_id,
                local_fen_after=move.fen_after,
                received_fen_applied=message.fen_applied,
            )
        now = self._clock.now_ms()
        if self._repo.set_delivery_state(game.game_id, move.seq, DeliveryState.ACKED, now):
            self._journal.record(
                EventKind.ACK_RECEIVED,
                game_id=game.game_id,
                reference=move.move_id,
                subject="move",
                seq=move.seq,
            )
            return InboundOutcome(IncomingDecision.ACK_ACCEPTED, game.game_id)
        self._journal.record(
            EventKind.ACK_DUPLICATE,
            game_id=game.game_id,
            reference=move.move_id,
            subject="move",
            previous_state=move.delivery_state.value if move.delivery_state else None,
        )
        return InboundOutcome(IncomingDecision.ACK_DUPLICATE, game.game_id)
