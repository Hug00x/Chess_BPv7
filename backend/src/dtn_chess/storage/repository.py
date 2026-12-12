"""Acesso a dados da partida. Todo o SQL da aplicação está neste módulo."""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from dtn_chess.game.model import (
    DeliveryState,
    EventKind,
    GameStatus,
    MoveOrigin,
    OutboxKey,
    TransmissionReason,
)
from dtn_chess.protocol.colors import Color
from dtn_chess.storage.database import Database

CURRENT = 1
NOT_CURRENT = 0


@dataclass(frozen=True)
class GameRecord:
    game_id: str
    created_ms: int
    initiator_eid: str
    white_eid: str
    black_eid: str
    initial_fen: str
    current_fen: str
    last_applied_seq: int
    status: GameStatus
    result: str | None
    termination: str | None
    confirmed_ms: int | None
    is_current: bool

    def eid_for(self, color: Color) -> str:
        return self.white_eid if color is Color.WHITE else self.black_eid

    @property
    def ordering_key(self) -> tuple[int, str]:
        """Ordem total usada para decidir qual de duas partidas é a mais recente."""
        return (self.created_ms, self.game_id)


@dataclass(frozen=True)
class MoveRecord:
    game_id: str
    seq: int
    move_id: str
    origin: MoveOrigin
    player: Color
    uci: str
    san: str
    fen_before: str
    fen_after: str
    content_sha256: str
    applied_ms: int
    applied_from_bid: str | None
    delivery_state: DeliveryState | None
    acked_ms: int | None


@dataclass(frozen=True)
class OutboxRecord:
    key: OutboxKey
    game_id: str
    payload: bytes
    created_ms: int


@dataclass(frozen=True)
class TransmissionRecord:
    bundle_id: str
    message_key: OutboxKey
    attempt: int
    reason: TransmissionReason
    submitted_ms: int
    creation_ms: int
    lifetime_ms: int
    payload_bytes: int


@dataclass(frozen=True)
class ReceptionRecord:
    bundle_id: str
    src_eid: str
    received_ms: int
    creation_ms: int | None
    lifetime_ms: int | None
    kind: str | None
    game_id: str | None
    reference: str | None
    seq: int | None
    decision: str
    reason: str | None
    detail: str | None
    payload: bytes


@dataclass(frozen=True)
class SnapshotRecord:
    snapshot_id: int
    bundle_id: str
    observation_point: str
    node_eid: str
    captured_ms: int
    cbor: bytes


@dataclass(frozen=True)
class EventRecord:
    event_id: int
    ts_ms: int
    kind: EventKind
    game_id: str | None
    reference: str | None
    bundle_id: str | None
    detail: dict[str, Any]


class GameRepository:
    """Operações de leitura/escrita; as transações são abertas pelo serviço."""

    def __init__(self, database: Database) -> None:
        self._db = database

    @property
    def database(self) -> Database:
        return self._db

    @property
    def _sql(self) -> sqlite3.Connection:
        return self._db.connection

    # ----- partidas -------------------------------------------------------

    def current_game(self) -> GameRecord | None:
        row = self._sql.execute("SELECT * FROM games WHERE is_current = ?", (CURRENT,)).fetchone()
        return _game(row) if row else None

    def find_game(self, game_id: str) -> GameRecord | None:
        row = self._sql.execute("SELECT * FROM games WHERE game_id = ?", (game_id,)).fetchone()
        return _game(row) if row else None

    def insert_current_game(
        self,
        *,
        game_id: str,
        created_ms: int,
        initiator_eid: str,
        white_eid: str,
        black_eid: str,
        initial_fen: str,
        status: GameStatus,
        confirmed_ms: int | None,
    ) -> None:
        self._sql.execute(
            "UPDATE games SET is_current = ?, status = CASE WHEN status IN (?, ?) "
            "THEN ? ELSE status END WHERE is_current = ?",
            (
                NOT_CURRENT,
                GameStatus.AWAITING_PEER.value,
                GameStatus.ACTIVE.value,
                GameStatus.SUPERSEDED.value,
                CURRENT,
            ),
        )
        self._sql.execute(
            "INSERT INTO games (game_id, created_ms, initiator_eid, white_eid, black_eid, "
            "initial_fen, current_fen, status, confirmed_ms, is_current) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                game_id,
                created_ms,
                initiator_eid,
                white_eid,
                black_eid,
                initial_fen,
                initial_fen,
                status.value,
                confirmed_ms,
                CURRENT,
            ),
        )

    def confirm_game(self, game_id: str, confirmed_ms: int) -> None:
        self._sql.execute(
            "UPDATE games SET status = ?, confirmed_ms = ? WHERE game_id = ? AND status = ?",
            (GameStatus.ACTIVE.value, confirmed_ms, game_id, GameStatus.AWAITING_PEER.value),
        )

    def advance_game(
        self,
        game_id: str,
        *,
        seq: int,
        fen: str,
        result: str | None,
        termination: str | None,
    ) -> None:
        """Avança exatamente um meio-lance; falha se a sequência não for a seguinte."""
        status = GameStatus.FINISHED if result else GameStatus.ACTIVE
        cursor = self._sql.execute(
            "UPDATE games SET last_applied_seq = ?, current_fen = ?, status = ?, "
            "result = ?, termination = ? WHERE game_id = ? AND last_applied_seq = ?",
            (seq, fen, status.value, result, termination, game_id, seq - 1),
        )
        if cursor.rowcount != 1:
            raise RuntimeError(f"Avanço fora de ordem na partida {game_id}: seq {seq}")

    # ----- jogadas --------------------------------------------------------

    def insert_move(self, move: MoveRecord) -> None:
        self._sql.execute(
            "INSERT INTO moves (game_id, seq, move_id, origin, player, uci, san, fen_before, "
            "fen_after, content_sha256, applied_ms, applied_from_bid, delivery_state, acked_ms) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                move.game_id,
                move.seq,
                move.move_id,
                move.origin.value,
                move.player.value,
                move.uci,
                move.san,
                move.fen_before,
                move.fen_after,
                move.content_sha256,
                move.applied_ms,
                move.applied_from_bid,
                move.delivery_state.value if move.delivery_state else None,
                move.acked_ms,
            ),
        )

    def find_move(self, game_id: str, seq: int) -> MoveRecord | None:
        row = self._sql.execute(
            "SELECT * FROM moves WHERE game_id = ? AND seq = ?", (game_id, seq)
        ).fetchone()
        return _move(row) if row else None

    def moves(self, game_id: str) -> list[MoveRecord]:
        rows = self._sql.execute(
            "SELECT * FROM moves WHERE game_id = ? ORDER BY seq", (game_id,)
        ).fetchall()
        return [_move(row) for row in rows]

    def set_delivery_state(
        self, game_id: str, seq: int, state: DeliveryState, acked_ms: int
    ) -> bool:
        """Confirma uma jogada local pendente; devolve False se já estava confirmada."""
        cursor = self._sql.execute(
            "UPDATE moves SET delivery_state = ?, acked_ms = ? "
            "WHERE game_id = ? AND seq = ? AND origin = ? AND delivery_state = ?",
            (
                state.value,
                acked_ms,
                game_id,
                seq,
                MoveOrigin.LOCAL.value,
                DeliveryState.AWAITING_ACK.value,
            ),
        )
        return cursor.rowcount == 1

    # ----- outbox e transmissões -----------------------------------------

    def put_outbox(self, key: OutboxKey, game_id: str, payload: bytes, created_ms: int) -> None:
        self._sql.execute(
            "INSERT INTO outbox (message_key, kind, game_id, payload, created_ms) "
            "VALUES (?, ?, ?, ?, ?)",
            (str(key), key.kind.value, game_id, payload, created_ms),
        )

    def find_outbox(self, key: OutboxKey) -> OutboxRecord | None:
        row = self._sql.execute(
            "SELECT * FROM outbox WHERE message_key = ?", (str(key),)
        ).fetchone()
        return _outbox(row) if row else None

    def outbox_without_transmission(self) -> list[OutboxRecord]:
        rows = self._sql.execute(
            "SELECT o.* FROM outbox o JOIN games g ON g.game_id = o.game_id "
            "WHERE g.is_current = ? AND NOT EXISTS "
            "(SELECT 1 FROM transmissions t WHERE t.message_key = o.message_key) "
            "ORDER BY o.created_ms, o.message_key",
            (CURRENT,),
        ).fetchall()
        return [_outbox(row) for row in rows]

    def next_attempt(self, key: OutboxKey) -> int:
        (latest,) = self._sql.execute(
            "SELECT COALESCE(MAX(attempt), 0) FROM transmissions WHERE message_key = ?",
            (str(key),),
        ).fetchone()
        return int(latest) + 1

    def insert_transmission(self, record: TransmissionRecord) -> None:
        self._sql.execute(
            "INSERT INTO transmissions (bundle_id, message_key, attempt, reason, submitted_ms, "
            "creation_ms, lifetime_ms, payload_bytes) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (
                record.bundle_id,
                str(record.message_key),
                record.attempt,
                record.reason.value,
                record.submitted_ms,
                record.creation_ms,
                record.lifetime_ms,
                record.payload_bytes,
            ),
        )

    def transmissions(self, key: OutboxKey) -> list[TransmissionRecord]:
        rows = self._sql.execute(
            "SELECT * FROM transmissions WHERE message_key = ? ORDER BY attempt", (str(key),)
        ).fetchall()
        return [_transmission(row) for row in rows]

    def transmissions_for_game(self, game_id: str) -> list[TransmissionRecord]:
        rows = self._sql.execute(
            "SELECT t.* FROM transmissions t JOIN outbox o ON o.message_key = t.message_key "
            "WHERE o.game_id = ? ORDER BY t.submitted_ms, t.bundle_id",
            (game_id,),
        ).fetchall()
        return [_transmission(row) for row in rows]

    def find_transmission(self, bundle_id: str) -> TransmissionRecord | None:
        row = self._sql.execute(
            "SELECT * FROM transmissions WHERE bundle_id = ?", (bundle_id,)
        ).fetchone()
        return _transmission(row) if row else None

    # ----- receções -------------------------------------------------------

    def has_reception(self, bundle_id: str) -> bool:
        row = self._sql.execute(
            "SELECT 1 FROM receptions WHERE bundle_id = ?", (bundle_id,)
        ).fetchone()
        return row is not None

    def insert_reception(self, record: ReceptionRecord) -> None:
        self._sql.execute(
            "INSERT INTO receptions (bundle_id, src_eid, received_ms, creation_ms, lifetime_ms, "
            "kind, game_id, reference, seq, decision, reason, detail, payload) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                record.bundle_id,
                record.src_eid,
                record.received_ms,
                record.creation_ms,
                record.lifetime_ms,
                record.kind,
                record.game_id,
                record.reference,
                record.seq,
                record.decision,
                record.reason,
                record.detail,
                record.payload,
            ),
        )

    def receptions_for_game(self, game_id: str) -> list[ReceptionRecord]:
        rows = self._sql.execute(
            "SELECT * FROM receptions WHERE game_id = ? ORDER BY received_ms, bundle_id",
            (game_id,),
        ).fetchall()
        return [_reception(row) for row in rows]

    def find_reception(self, bundle_id: str) -> ReceptionRecord | None:
        row = self._sql.execute(
            "SELECT * FROM receptions WHERE bundle_id = ?", (bundle_id,)
        ).fetchone()
        return _reception(row) if row else None

    # ----- snapshots CBOR -------------------------------------------------

    def put_snapshot(
        self, bundle_id: str, observation_point: str, node_eid: str, captured_ms: int, cbor: bytes
    ) -> None:
        self._sql.execute(
            "INSERT OR IGNORE INTO bundle_snapshots "
            "(bundle_id, observation_point, node_eid, captured_ms, cbor) VALUES (?, ?, ?, ?, ?)",
            (bundle_id, observation_point, node_eid, captured_ms, cbor),
        )

    def snapshots(self, bundle_id: str) -> list[SnapshotRecord]:
        rows = self._sql.execute(
            "SELECT * FROM bundle_snapshots WHERE bundle_id = ? ORDER BY captured_ms",
            (bundle_id,),
        ).fetchall()
        return [_snapshot(row) for row in rows]

    def snapshot_bundle_ids(self) -> set[str]:
        rows = self._sql.execute("SELECT DISTINCT bundle_id FROM bundle_snapshots").fetchall()
        return {row["bundle_id"] for row in rows}

    # ----- eventos e definições ------------------------------------------

    def insert_event(
        self,
        *,
        ts_ms: int,
        kind: EventKind,
        game_id: str | None,
        reference: str | None,
        bundle_id: str | None,
        detail: dict[str, Any],
    ) -> EventRecord:
        cursor = self._sql.execute(
            "INSERT INTO events (ts_ms, kind, game_id, reference, bundle_id, detail) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (ts_ms, kind.value, game_id, reference, bundle_id, json.dumps(detail, sort_keys=True)),
        )
        return EventRecord(
            event_id=int(cursor.lastrowid or 0),
            ts_ms=ts_ms,
            kind=kind,
            game_id=game_id,
            reference=reference,
            bundle_id=bundle_id,
            detail=detail,
        )

    def events(self, *, after_id: int = 0, limit: int | None = None) -> list[EventRecord]:
        query = "SELECT * FROM events WHERE event_id > ? ORDER BY event_id"
        parameters: Sequence[Any] = (after_id,)
        if limit is not None:
            query = (
                "SELECT * FROM (SELECT * FROM events WHERE event_id > ? "
                "ORDER BY event_id DESC LIMIT ?) ORDER BY event_id"
            )
            parameters = (after_id, limit)
        return [_event(row) for row in self._sql.execute(query, parameters).fetchall()]

    def count_events(self, game_id: str, kind: EventKind) -> int:
        (count,) = self._sql.execute(
            "SELECT COUNT(*) FROM events WHERE game_id = ? AND kind = ?", (game_id, kind.value)
        ).fetchone()
        return int(count)

    def events_for_game(self, game_id: str, kind: EventKind) -> list[EventRecord]:
        rows = self._sql.execute(
            "SELECT * FROM events WHERE game_id = ? AND kind = ? ORDER BY event_id",
            (game_id, kind.value),
        ).fetchall()
        return [_event(row) for row in rows]

    def get_setting(self, name: str) -> str | None:
        row = self._sql.execute("SELECT value FROM settings WHERE name = ?", (name,)).fetchone()
        return row["value"] if row else None

    def set_setting(self, name: str, value: str) -> None:
        self._sql.execute(
            "INSERT INTO settings (name, value) VALUES (?, ?) "
            "ON CONFLICT(name) DO UPDATE SET value = excluded.value",
            (name, value),
        )


def _game(row: sqlite3.Row) -> GameRecord:
    return GameRecord(
        game_id=row["game_id"],
        created_ms=row["created_ms"],
        initiator_eid=row["initiator_eid"],
        white_eid=row["white_eid"],
        black_eid=row["black_eid"],
        initial_fen=row["initial_fen"],
        current_fen=row["current_fen"],
        last_applied_seq=row["last_applied_seq"],
        status=GameStatus(row["status"]),
        result=row["result"],
        termination=row["termination"],
        confirmed_ms=row["confirmed_ms"],
        is_current=bool(row["is_current"]),
    )


def _move(row: sqlite3.Row) -> MoveRecord:
    state = row["delivery_state"]
    return MoveRecord(
        game_id=row["game_id"],
        seq=row["seq"],
        move_id=row["move_id"],
        origin=MoveOrigin(row["origin"]),
        player=Color(row["player"]),
        uci=row["uci"],
        san=row["san"],
        fen_before=row["fen_before"],
        fen_after=row["fen_after"],
        content_sha256=row["content_sha256"],
        applied_ms=row["applied_ms"],
        applied_from_bid=row["applied_from_bid"],
        delivery_state=DeliveryState(state) if state else None,
        acked_ms=row["acked_ms"],
    )


def _outbox(row: sqlite3.Row) -> OutboxRecord:
    return OutboxRecord(
        key=OutboxKey.parse(row["message_key"]),
        game_id=row["game_id"],
        payload=bytes(row["payload"]),
        created_ms=row["created_ms"],
    )


def _transmission(row: sqlite3.Row) -> TransmissionRecord:
    return TransmissionRecord(
        bundle_id=row["bundle_id"],
        message_key=OutboxKey.parse(row["message_key"]),
        attempt=row["attempt"],
        reason=TransmissionReason(row["reason"]),
        submitted_ms=row["submitted_ms"],
        creation_ms=row["creation_ms"],
        lifetime_ms=row["lifetime_ms"],
        payload_bytes=row["payload_bytes"],
    )


def _reception(row: sqlite3.Row) -> ReceptionRecord:
    return ReceptionRecord(
        bundle_id=row["bundle_id"],
        src_eid=row["src_eid"],
        received_ms=row["received_ms"],
        creation_ms=row["creation_ms"],
        lifetime_ms=row["lifetime_ms"],
        kind=row["kind"],
        game_id=row["game_id"],
        reference=row["reference"],
        seq=row["seq"],
        decision=row["decision"],
        reason=row["reason"],
        detail=row["detail"],
        payload=bytes(row["payload"]),
    )


def _snapshot(row: sqlite3.Row) -> SnapshotRecord:
    return SnapshotRecord(
        snapshot_id=row["snapshot_id"],
        bundle_id=row["bundle_id"],
        observation_point=row["observation_point"],
        node_eid=row["node_eid"],
        captured_ms=row["captured_ms"],
        cbor=bytes(row["cbor"]),
    )


def _event(row: sqlite3.Row) -> EventRecord:
    return EventRecord(
        event_id=row["event_id"],
        ts_ms=row["ts_ms"],
        kind=EventKind(row["kind"]),
        game_id=row["game_id"],
        reference=row["reference"],
        bundle_id=row["bundle_id"],
        detail=json.loads(row["detail"]),
    )
