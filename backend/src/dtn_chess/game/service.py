"""Casos de uso do jogador e receção de bundles, serializados por um único lock.

Fluxo de uma jogada local: validar -> transação (jogada + avanço + outbox) ->
submeter ao BPA local -> registar a transmissão (bundle ID real).
Fluxo de uma entrega: registar a receção -> decidir (InboundProcessor) dentro da
mesma transação -> submeter o ACK depois do commit.
Nunca há rollback unilateral de uma jogada já aplicada.
"""

from __future__ import annotations

import asyncio
import json
import secrets
from datetime import UTC, datetime

from dtn_chess.bp.ports import (
    BpaError,
    BundleCapturer,
    BundleSubmitter,
    Delivery,
    StoredBundle,
)
from dtn_chess.game.clock import Clock
from dtn_chess.game.errors import (
    GameFinishedError,
    GameNotConfirmedError,
    InvalidMoveError,
    NoCurrentGameError,
    NotResendableError,
    NotYourTurnError,
    UnknownMessageError,
)
from dtn_chess.game.inbound import InboundOutcome, InboundProcessor, PlayerIdentity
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
    TransmissionReason,
)
from dtn_chess.protocol.colors import Color, color_for_seq
from dtn_chess.protocol.messages import (
    AckMessage,
    MoveMessage,
    NewGameMessage,
    ProtocolError,
    content_digest,
    decode_message,
    encode_message,
)
from dtn_chess.protocol.rules import INITIAL_FEN, ChessRules, IllegalMoveError
from dtn_chess.settings import validate_lifetime
from dtn_chess.storage.repository import (
    GameRecord,
    GameRepository,
    MoveRecord,
    OutboxRecord,
    ReceptionRecord,
    TransmissionRecord,
)

OBSERVATION_LOCAL_STORE = "local_store_after_submit"
"""Bytes lidos do armazenamento do BPA local logo após a submissão."""
OBSERVATION_DELIVERED = "delivered_to_application"
"""Bytes entregues pelo BPA local ao endpoint da aplicação (WebSocket, modo bundle)."""

LIFETIME_SETTING = "bundle_lifetime_ms"
GAME_ID_TIME_FORMAT = "%Y%m%dT%H%M%S"
GAME_ID_RANDOM_BYTES = 2
MS_PER_S = 1_000
RESENDABLE_KINDS = frozenset({MessageKind.NEW_GAME, MessageKind.MOVE})
ACK_KINDS = frozenset({MessageKind.ACK_MOVE, MessageKind.ACK_NEW_GAME})


class GameService:
    def __init__(
        self,
        *,
        repository: GameRepository,
        rules: ChessRules,
        submitter: BundleSubmitter,
        capturer: BundleCapturer,
        identity: PlayerIdentity,
        journal: Journal,
        clock: Clock,
        default_lifetime_ms: int,
        ack_timeout_s: float,
    ) -> None:
        self._repo = repository
        self._rules = rules
        self._submitter = submitter
        self._capturer = capturer
        self._identity = identity
        self._journal = journal
        self._clock = clock
        self._ack_timeout_ms = round(ack_timeout_s * MS_PER_S)
        self._inbound = InboundProcessor(repository, rules, identity, journal, clock)
        self._lock = asyncio.Lock()
        stored_lifetime = repository.get_setting(LIFETIME_SETTING)
        self._lifetime_ms = int(stored_lifetime) if stored_lifetime else default_lifetime_ms
        self._timeouts_reported: set[tuple[str, int]] = set()
        self._drop_next_ack = False
        self._suppressed_acks: set[OutboxKey] = set()

    @property
    def identity(self) -> PlayerIdentity:
        return self._identity

    @property
    def bundle_lifetime_ms(self) -> int:
        return self._lifetime_ms

    @property
    def ack_timeout_ms(self) -> int:
        return self._ack_timeout_ms

    @property
    def repository(self) -> GameRepository:
        return self._repo

    # ===== comandos do jogador local =====================================

    async def start_new_game(self) -> GameRecord:
        async with self._lock:
            try:
                now = self._clock.now_ms()
                previous = self._repo.current_game()
                created_ms = _creation_after(previous, now)
                message = NewGameMessage.create(
                    game_id=self._new_game_id(created_ms),
                    created_ms=created_ms,
                    white_eid=self._identity.eid_for(Color.WHITE),
                    black_eid=self._identity.eid_for(Color.BLACK),
                    initial_fen=INITIAL_FEN,
                )
                key = OutboxKey(MessageKind.NEW_GAME, message.game_id)
                with self._journal.transaction():
                    self._repo.insert_current_game(
                        game_id=message.game_id,
                        created_ms=created_ms,
                        initiator_eid=self._identity.local_eid,
                        white_eid=message.white_eid,
                        black_eid=message.black_eid,
                        initial_fen=message.initial_fen,
                        status=GameStatus.AWAITING_PEER,
                        confirmed_ms=None,
                    )
                    if previous is not None and previous.status in (
                        GameStatus.ACTIVE,
                        GameStatus.AWAITING_PEER,
                    ):
                        self._journal.record(
                            EventKind.GAME_SUPERSEDED,
                            game_id=previous.game_id,
                            superseded_by=message.game_id,
                        )
                    self._repo.put_outbox(key, message.game_id, encode_message(message), now)
                    self._journal.record(
                        EventKind.GAME_CREATED,
                        game_id=message.game_id,
                        reference=str(key),
                        color=self._identity.local_color.value,
                    )
                await self._submit(self._outbox(key), TransmissionReason.INITIAL)
                return _persisted(self._repo.find_game(message.game_id), message.game_id)
            finally:
                self._journal.publish()

    async def play_move(self, uci: str) -> MoveRecord:
        async with self._lock:
            try:
                game = self._require_playable_game()
                seq = game.last_applied_seq + 1
                if color_for_seq(seq) is not self._identity.local_color:
                    raise NotYourTurnError()
                try:
                    applied = self._rules.apply(game.current_fen, uci)
                except IllegalMoveError as error:
                    raise InvalidMoveError(str(error)) from error
                message = MoveMessage.create(
                    game_id=game.game_id,
                    seq=seq,
                    move=applied.uci,
                    fen_before=game.current_fen,
                    fen_after=applied.fen_after,
                )
                key = OutboxKey(MessageKind.MOVE, message.move_id)
                now = self._clock.now_ms()
                with self._journal.transaction():
                    self._repo.insert_move(
                        MoveRecord(
                            game_id=game.game_id,
                            seq=seq,
                            move_id=message.move_id,
                            origin=MoveOrigin.LOCAL,
                            player=message.player,
                            uci=applied.uci,
                            san=applied.san,
                            fen_before=game.current_fen,
                            fen_after=applied.fen_after,
                            content_sha256=content_digest(message),
                            applied_ms=now,
                            applied_from_bid=None,
                            delivery_state=DeliveryState.AWAITING_ACK,
                            acked_ms=None,
                        )
                    )
                    self._repo.advance_game(
                        game.game_id,
                        seq=seq,
                        fen=applied.fen_after,
                        result=applied.outcome.result if applied.outcome else None,
                        termination=applied.outcome.termination if applied.outcome else None,
                    )
                    self._repo.put_outbox(key, game.game_id, encode_message(message), now)
                    self._journal.record(
                        EventKind.MOVE_PLAYED,
                        game_id=game.game_id,
                        reference=message.move_id,
                        seq=seq,
                        uci=applied.uci,
                        san=applied.san,
                        fen_after=applied.fen_after,
                    )
                    if applied.outcome:
                        self._journal.record(
                            EventKind.GAME_FINISHED,
                            game_id=game.game_id,
                            result=applied.outcome.result,
                            termination=applied.outcome.termination,
                        )
                await self._submit(self._outbox(key), TransmissionReason.INITIAL)
                return _persisted(self._repo.find_move(game.game_id, seq), message.move_id)
            finally:
                self._journal.publish()

    async def resend(self, key: OutboxKey) -> TransmissionRecord | None:
        """Mesma mensagem lógica (bytes idênticos) num bundle novo, com novo timestamp BPv7."""
        async with self._lock:
            try:
                if key.kind not in RESENDABLE_KINDS:
                    raise NotResendableError("Só jogadas e pedidos de partida são reenviados.")
                record = self._repo.find_outbox(key)
                if record is None:
                    raise UnknownMessageError(str(key))
                game = self._repo.current_game()
                if game is None or game.game_id != record.game_id:
                    raise NotResendableError(
                        "A mensagem pertence a uma partida que já não está em curso."
                    )
                return await self._submit(record, TransmissionReason.MANUAL_RESEND)
            finally:
                self._journal.publish()

    async def set_bundle_lifetime(self, lifetime_ms: int) -> None:
        validate_lifetime(lifetime_ms)
        async with self._lock:
            with self._repo.database.transaction():
                self._repo.set_setting(LIFETIME_SETTING, str(lifetime_ms))
            self._lifetime_ms = lifetime_ms

    # ===== entrada vinda do BPA local ====================================

    async def handle_delivery(self, delivery: Delivery) -> IncomingDecision:
        async with self._lock:
            try:
                return await self._handle_delivery(delivery)
            finally:
                self._journal.publish()

    async def _handle_delivery(self, delivery: Delivery) -> IncomingDecision:
        bundle_id = str(delivery.bundle_id)
        if self._repo.has_reception(bundle_id):
            self._journal.record(
                EventKind.DUPLICATE_DETECTED, bundle_id=bundle_id, level="bundle_id"
            )
            return IncomingDecision.BUNDLE_ALREADY_PROCESSED

        now = self._clock.now_ms()
        message = None
        if delivery.source != self._identity.remote_eid:
            outcome = InboundOutcome.rejected(
                RejectionReason.WRONG_SOURCE, None, source=delivery.source
            )
        else:
            try:
                message = decode_message(delivery.payload)
            except ProtocolError as error:
                outcome = InboundOutcome.rejected(
                    RejectionReason.MALFORMED_PAYLOAD, None, error=str(error)
                )
            else:
                outcome = None

        with self._journal.transaction():
            self._repo.put_snapshot(
                bundle_id, OBSERVATION_DELIVERED, self._identity.local_eid, now, delivery.cbor
            )
            self._journal.record(
                EventKind.BUNDLE_DELIVERED,
                game_id=getattr(message, "game_id", None),
                reference=_reference_of(message),
                bundle_id=bundle_id,
                source=delivery.source,
                message_type=getattr(message, "type", None),
                message_kind=_kind_of(message),
                seq=getattr(message, "seq", None),
                payload_bytes=len(delivery.payload),
                bundle_bytes=len(delivery.cbor),
                lifetime_ms=delivery.lifetime_ms,
                creation_ms=delivery.bundle_id.creation_unix_ms,
            )
            if outcome is None:
                outcome = self._dispatch(message, bundle_id)
            if outcome.decision is IncomingDecision.REJECTED:
                self._journal.record(
                    EventKind.MESSAGE_REJECTED,
                    game_id=outcome.game_id,
                    bundle_id=bundle_id,
                    reason=outcome.reason.value if outcome.reason else None,
                    **outcome.detail,
                )
            self._repo.insert_reception(
                ReceptionRecord(
                    bundle_id=bundle_id,
                    src_eid=delivery.source,
                    received_ms=now,
                    creation_ms=delivery.bundle_id.creation_unix_ms,
                    lifetime_ms=delivery.lifetime_ms,
                    kind=_kind_of(message),
                    game_id=getattr(message, "game_id", None),
                    reference=_reference_of(message),
                    seq=getattr(message, "seq", None),
                    decision=outcome.decision.value,
                    reason=outcome.reason.value if outcome.reason else None,
                    detail=_json(outcome.detail),
                    payload=delivery.payload,
                )
            )
        if outcome.ack_key is not None:
            reason = (
                TransmissionReason.INITIAL
                if outcome.decision in (IncomingDecision.APPLIED, IncomingDecision.GAME_ACCEPTED)
                else TransmissionReason.DUPLICATE_REACK
            )
            await self._submit(self._outbox(outcome.ack_key), reason)
        return outcome.decision

    def _dispatch(
        self, message: NewGameMessage | MoveMessage | AckMessage | None, bundle_id: str
    ) -> InboundOutcome:
        if isinstance(message, MoveMessage):
            return self._inbound.on_move(message, bundle_id)
        if isinstance(message, AckMessage):
            return self._inbound.on_ack(message)
        if isinstance(message, NewGameMessage):
            return self._inbound.on_new_game(message)
        raise TypeError(f"Mensagem sem tratamento: {message!r}")

    # ===== manutenção ====================================================

    async def recover_outbox(self) -> int:
        """Submete mensagens persistidas que o BPA nunca aceitou (ex.: após reinício)."""
        async with self._lock:
            try:
                submitted = 0
                for record in self._repo.outbox_without_transmission():
                    if record.key in self._suppressed_acks:
                        continue
                    if await self._submit(record, TransmissionReason.RECOVERY):
                        submitted += 1
                return submitted
            finally:
                self._journal.publish()

    async def check_ack_timeouts(self) -> None:
        """Assinala «timeout da aplicação»: não altera a jogada nem a reenvia."""
        async with self._lock:
            try:
                game = self._repo.current_game()
                if game is None:
                    return
                now = self._clock.now_ms()
                for key in self._awaiting_ack_keys(game):
                    transmissions = self._repo.transmissions(key)
                    if not transmissions:
                        continue
                    latest = transmissions[-1]
                    marker = (str(key), latest.attempt)
                    waited_ms = now - latest.submitted_ms
                    if waited_ms >= self._ack_timeout_ms and marker not in self._timeouts_reported:
                        self._timeouts_reported.add(marker)
                        self._journal.record(
                            EventKind.ACK_TIMEOUT,
                            game_id=game.game_id,
                            reference=str(key),
                            bundle_id=latest.bundle_id,
                            attempt=latest.attempt,
                            waited_ms=waited_ms,
                            timeout_ms=self._ack_timeout_ms,
                        )
            finally:
                self._journal.publish()

    async def observe_local_store(self, *, added: list[StoredBundle], removed: list[str]) -> None:
        """Regista o que o BPA local passou a guardar ou deixou de guardar."""
        async with self._lock:
            try:
                for item in added:
                    transmission = self._repo.find_transmission(item.bundle_id)
                    self._journal.record(
                        EventKind.BPA_STORE_ADDED,
                        game_id=self._game_of(transmission),
                        reference=str(transmission.message_key) if transmission else None,
                        bundle_id=item.bundle_id,
                        constraints=sorted(item.constraints),
                    )
                for bundle_id in removed:
                    transmission = self._repo.find_transmission(bundle_id)
                    self._journal.record(
                        EventKind.BPA_STORE_REMOVED,
                        game_id=self._game_of(transmission),
                        reference=str(transmission.message_key) if transmission else None,
                        bundle_id=bundle_id,
                    )
            finally:
                self._journal.publish()

    async def record_connection_change(
        self, channel: str, connected: bool, error: str | None
    ) -> None:
        async with self._lock:
            try:
                self._journal.record(
                    EventKind.BPA_CONNECTION, channel=channel, connected=connected, error=error
                )
            finally:
                self._journal.publish()

    def _game_of(self, transmission: TransmissionRecord | None) -> str | None:
        if transmission is None:
            return None
        record = self._repo.find_outbox(transmission.message_key)
        return record.game_id if record else None

    def awaiting_ack_keys(self, game: GameRecord) -> list[OutboxKey]:
        return self._awaiting_ack_keys(game)

    def _awaiting_ack_keys(self, game: GameRecord) -> list[OutboxKey]:
        keys: list[OutboxKey] = []
        if game.status is GameStatus.AWAITING_PEER:
            keys.append(OutboxKey(MessageKind.NEW_GAME, game.game_id))
        keys.extend(
            OutboxKey(MessageKind.MOVE, move.move_id)
            for move in self._repo.moves(game.game_id)
            if move.delivery_state is DeliveryState.AWAITING_ACK
        )
        return keys

    # ===== instrumentação de testes (desligada por omissão) ===============

    async def drop_next_ack(self) -> None:
        async with self._lock:
            self._drop_next_ack = True

    async def send_raw(self, payload: bytes) -> TransmissionRecord | None:
        """Envia bytes arbitrários num bundle real (só para T4c: sequência futura)."""
        async with self._lock:
            try:
                game = self._repo.current_game()
                if game is None:
                    raise NoCurrentGameError()
                now = self._clock.now_ms()
                key = OutboxKey(
                    MessageKind.TEST_RAW, f"{now}-{secrets.token_hex(GAME_ID_RANDOM_BYTES)}"
                )
                with self._journal.transaction():
                    self._repo.put_outbox(key, game.game_id, payload, now)
                    self._journal.record(
                        EventKind.TEST_HOOK,
                        game_id=game.game_id,
                        reference=str(key),
                        action="send_raw",
                        payload_bytes=len(payload),
                    )
                return await self._submit(self._outbox(key), TransmissionReason.TEST_HOOK)
            finally:
                self._journal.publish()

    # ===== apoio =========================================================

    async def _submit(
        self, record: OutboxRecord, reason: TransmissionReason
    ) -> TransmissionRecord | None:
        if record.key.kind is MessageKind.ACK_MOVE and self._drop_next_ack:
            self._drop_next_ack = False
            self._suppressed_acks.add(record.key)
            self._journal.record(
                EventKind.TEST_HOOK,
                game_id=record.game_id,
                reference=str(record.key),
                action="ack_suppressed",
            )
            return None
        lifetime_ms = self._lifetime_ms
        try:
            receipt = await self._submitter.submit(
                self._identity.remote_eid, record.payload, lifetime_ms
            )
        except BpaError as error:
            self._journal.record(
                EventKind.BUNDLE_SUBMIT_FAILED,
                game_id=record.game_id,
                reference=str(record.key),
                reason=reason.value,
                error=str(error),
            )
            return None
        now = self._clock.now_ms()
        with self._journal.transaction():
            transmission = TransmissionRecord(
                bundle_id=str(receipt.bundle_id),
                message_key=record.key,
                attempt=self._repo.next_attempt(record.key),
                reason=reason,
                submitted_ms=now,
                creation_ms=receipt.bundle_id.creation_unix_ms,
                lifetime_ms=lifetime_ms,
                payload_bytes=receipt.payload_bytes,
            )
            self._repo.insert_transmission(transmission)
            self._journal.record(
                EventKind.BUNDLE_SUBMITTED,
                game_id=record.game_id,
                reference=str(record.key),
                bundle_id=transmission.bundle_id,
                message_kind=record.key.kind.value,
                attempt=transmission.attempt,
                reason=reason.value,
                payload_bytes=transmission.payload_bytes,
                lifetime_ms=lifetime_ms,
                creation_ms=transmission.creation_ms,
            )
        await self._capture(transmission.bundle_id)
        return transmission

    async def _capture(self, bundle_id: str) -> None:
        try:
            cbor = await self._capturer.capture(bundle_id)
        except BpaError:
            return
        if cbor is None:
            return
        with self._repo.database.transaction():
            self._repo.put_snapshot(
                bundle_id,
                OBSERVATION_LOCAL_STORE,
                self._identity.local_eid,
                self._clock.now_ms(),
                cbor,
            )

    def _outbox(self, key: OutboxKey) -> OutboxRecord:
        record = self._repo.find_outbox(key)
        if record is None:
            raise UnknownMessageError(str(key))
        return record

    def _require_playable_game(self) -> GameRecord:
        game = self._repo.current_game()
        if game is None:
            raise NoCurrentGameError()
        if game.status is GameStatus.AWAITING_PEER:
            raise GameNotConfirmedError()
        if game.status is GameStatus.FINISHED:
            raise GameFinishedError()
        return game

    def _new_game_id(self, now_ms: int) -> str:
        instant = datetime.fromtimestamp(now_ms / MS_PER_S, tz=UTC)
        return (
            f"g-{instant.strftime(GAME_ID_TIME_FORMAT)}-{secrets.token_hex(GAME_ID_RANDOM_BYTES)}"
        )


def _creation_after(current: GameRecord | None, now_ms: int) -> int:
    """Instante de criação estritamente posterior ao da partida atual.

    A ordem entre partidas é (created_ms, game_id). Se o relógio deste portátil
    estiver atrasado em relação ao do adversário, ou se duas partidas forem
    criadas no mesmo milissegundo, a partida nova continua a ser a mais recente.
    """
    if current is None:
        return now_ms
    return max(now_ms, current.created_ms + 1)


def _persisted[T](record: T | None, reference: str) -> T:
    if record is None:
        raise RuntimeError(f"Registo acabado de gravar não encontrado: {reference}")
    return record


def _kind_of(message: NewGameMessage | MoveMessage | AckMessage | None) -> str | None:
    if isinstance(message, AckMessage):
        return f"ack_{message.subject.value}"
    return getattr(message, "type", None)


def _reference_of(message: NewGameMessage | MoveMessage | AckMessage | None) -> str | None:
    if isinstance(message, (MoveMessage, AckMessage)):
        return message.move_id or message.game_id
    if isinstance(message, NewGameMessage):
        return message.game_id
    return None


def _json(detail: dict[str, object]) -> str | None:
    return json.dumps(detail, sort_keys=True) if detail else None
