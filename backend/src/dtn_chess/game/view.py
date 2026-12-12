"""Vistas só de leitura para o frontend e para os executores de experiências."""

from __future__ import annotations

from collections import Counter
from typing import Any

from dtn_chess.bp.inspection import inspect_bytes
from dtn_chess.game.clock import Clock
from dtn_chess.game.model import (
    DeliveryState,
    EventKind,
    GameStatus,
    MessageKind,
    MoveOrigin,
    OutboxKey,
)
from dtn_chess.game.service import GameService
from dtn_chess.monitoring.status import BpaStatus
from dtn_chess.protocol.colors import color_for_seq
from dtn_chess.protocol.rules import ChessRules
from dtn_chess.storage.repository import (
    EventRecord,
    GameRecord,
    GameRepository,
    MoveRecord,
    ReceptionRecord,
    TransmissionRecord,
)

DEFAULT_EVENT_LIMIT = 200
# Bytes lidos do armazenamento do BPA local (to_cbor do dtn7-rs), não do fio.
BYTES_FROM_LOCAL_BPA = "resserializacao_do_BPA_local"


class GameView:
    def __init__(
        self,
        *,
        service: GameService,
        rules: ChessRules,
        status: BpaStatus,
        clock: Clock,
        node_name: str,
        telemetry_url: str | None,
        test_hooks_enabled: bool,
    ) -> None:
        self._service = service
        self._rules = rules
        self._repo = service.repository
        self._status = status
        self._clock = clock
        self._node_name = node_name
        self._telemetry_url = telemetry_url
        self._test_hooks_enabled = test_hooks_enabled

    # ----- estado completo ------------------------------------------------

    def current_game_id(self) -> str | None:
        game = self._repo.current_game()
        return game.game_id if game else None

    def config(self) -> dict[str, Any]:
        identity = self._service.identity
        return {
            "node_name": self._node_name,
            "local_eid": identity.local_eid,
            "remote_eid": identity.remote_eid,
            "color": identity.local_color.value,
            "telemetry_url": self._telemetry_url,
            "test_hooks_enabled": self._test_hooks_enabled,
        }

    def snapshot(self) -> dict[str, Any]:
        now = self._clock.now_ms()
        game = self._repo.current_game()
        return {
            "server_time_ms": now,
            "node": self.config(),
            "bpa": self._status.as_dict(),
            "settings": {
                "bundle_lifetime_ms": self._service.bundle_lifetime_ms,
                "ack_timeout_ms": self._service.ack_timeout_ms,
            },
            "game": self._game(game) if game else None,
            "moves": [self._move(move, now) for move in self._repo.moves(game.game_id)]
            if game
            else [],
            "pending": self._pending(game, now) if game else [],
            "counters": self._counters(game) if game else {},
        }

    def _game(self, game: GameRecord) -> dict[str, Any]:
        identity = self._service.identity
        next_seq = game.last_applied_seq + 1
        turn = color_for_seq(next_seq)
        can_move = game.status is GameStatus.ACTIVE and turn is identity.local_color
        return {
            "game_id": game.game_id,
            "status": game.status.value,
            "created_ms": game.created_ms,
            "confirmed_ms": game.confirmed_ms,
            "initiator": "local" if game.initiator_eid == identity.local_eid else "remote",
            "white_eid": game.white_eid,
            "black_eid": game.black_eid,
            "fen": game.current_fen,
            "last_applied_seq": game.last_applied_seq,
            "turn": turn.value,
            "my_turn": turn is identity.local_color,
            "can_move": can_move,
            "legal_moves": self._rules.legal_moves(game.current_fen) if can_move else [],
            "check_square": self._rules.checked_king_square(game.current_fen),
            "result": game.result,
            "termination": game.termination,
        }

    def _move(self, move: MoveRecord, now: int) -> dict[str, Any]:
        document: dict[str, Any] = {
            "seq": move.seq,
            "move_id": move.move_id,
            "origin": move.origin.value,
            "player": move.player.value,
            "uci": move.uci,
            "san": move.san,
            "fen_before": move.fen_before,
            "fen_after": move.fen_after,
            "applied_ms": move.applied_ms,
            "applied_from_bundle": move.applied_from_bid,
            "delivery_state": move.delivery_state.value if move.delivery_state else None,
            "acked_ms": move.acked_ms,
        }
        if move.origin is MoveOrigin.LOCAL:
            key = OutboxKey(MessageKind.MOVE, move.move_id)
            document["message_key"] = str(key)
            document["transmissions"] = [
                self._transmission(item, now) for item in self._repo.transmissions(key)
            ]
        return document

    def _pending(self, game: GameRecord, now: int) -> list[dict[str, Any]]:
        pending = []
        for key in self._service.awaiting_ack_keys(game):
            transmissions = self._repo.transmissions(key)
            latest = transmissions[-1] if transmissions else None
            move = (
                self._repo.find_move(game.game_id, int(key.reference.rsplit(":", 1)[1]))
                if key.kind is MessageKind.MOVE
                else None
            )
            pending.append(
                {
                    "message_key": str(key),
                    "kind": key.kind.value,
                    "reference": key.reference,
                    "seq": move.seq if move else 0,
                    "san": move.san if move else None,
                    "uci": move.uci if move else None,
                    "submitted": latest is not None,
                    "attempts": len(transmissions),
                    "transmissions": [self._transmission(item, now) for item in transmissions],
                    "waiting_ms": now - latest.submitted_ms if latest else None,
                    "ack_timed_out": bool(
                        latest and now - latest.submitted_ms >= self._service.ack_timeout_ms
                    ),
                    "all_lifetimes_elapsed": bool(transmissions)
                    and all(now >= item.creation_ms + item.lifetime_ms for item in transmissions),
                }
            )
        return pending

    def _transmission(self, item: TransmissionRecord, now: int) -> dict[str, Any]:
        expires_ms = item.creation_ms + item.lifetime_ms
        return {
            "bundle_id": item.bundle_id,
            "attempt": item.attempt,
            "reason": item.reason.value,
            "submitted_ms": item.submitted_ms,
            "creation_ms": item.creation_ms,
            "lifetime_ms": item.lifetime_ms,
            "expires_ms": expires_ms,
            "lifetime_elapsed": now >= expires_ms,
            "payload_bytes": item.payload_bytes,
        }

    def _counters(self, game: GameRecord) -> dict[str, int]:
        game_id = game.game_id
        return {
            "duplicates_detected": self._repo.count_events(game_id, EventKind.DUPLICATE_DETECTED),
            "rejections": self._repo.count_events(game_id, EventKind.MESSAGE_REJECTED),
            "implicit_acks": self._repo.count_events(game_id, EventKind.IMPLICIT_ACK),
            "bundles_submitted": self._repo.count_events(game_id, EventKind.BUNDLE_SUBMITTED),
            "bundles_delivered": self._repo.count_events(game_id, EventKind.BUNDLE_DELIVERED),
        }

    # ----- eventos --------------------------------------------------------

    def events(
        self, after_id: int = 0, limit: int | None = DEFAULT_EVENT_LIMIT
    ) -> list[dict[str, Any]]:
        return [event_to_dict(event) for event in self._repo.events(after_id=after_id, limit=limit)]

    # ----- histórico e inspetor -------------------------------------------

    def bundles(self) -> list[dict[str, Any]]:
        game = self._repo.current_game()
        if game is None:
            return []
        captured = self._repo.snapshot_bundle_ids()
        history: list[dict[str, Any]] = []
        for item in self._repo.transmissions_for_game(game.game_id):
            history.append(
                {
                    "bundle_id": item.bundle_id,
                    "direction": "out",
                    "message_key": str(item.message_key),
                    "kind": item.message_key.kind.value,
                    "attempt": item.attempt,
                    "reason": item.reason.value,
                    "ts_ms": item.submitted_ms,
                    "payload_bytes": item.payload_bytes,
                    "captured": item.bundle_id in captured,
                }
            )
        for item in self._repo.receptions_for_game(game.game_id):
            history.append(
                {
                    "bundle_id": item.bundle_id,
                    "direction": "in",
                    "message_key": None,
                    "kind": item.kind,
                    "reference": item.reference,
                    "seq": item.seq,
                    "decision": item.decision,
                    "reason": item.reason,
                    "ts_ms": item.received_ms,
                    "payload_bytes": len(item.payload),
                    "captured": item.bundle_id in captured,
                }
            )
        return sorted(history, key=lambda entry: (entry["ts_ms"], entry["bundle_id"]))

    def inspect(self, bundle_id: str) -> dict[str, Any]:
        observations = []
        for snapshot in self._repo.snapshots(bundle_id):
            observations.append(
                {
                    "observation_point": snapshot.observation_point,
                    "node_eid": snapshot.node_eid,
                    "captured_ms": snapshot.captured_ms,
                    "bytes_origin": BYTES_FROM_LOCAL_BPA,
                    **inspect_bytes(snapshot.cbor),
                }
            )
        transmission = self._repo.find_transmission(bundle_id)
        reception = self._repo.find_reception(bundle_id)
        return {
            "bundle_id": bundle_id,
            "direction": "out" if transmission else "in" if reception else None,
            "message_key": str(transmission.message_key) if transmission else None,
            "payload_utf8": _payload_text(transmission, reception, self._repo),
            "observations": observations,
        }

    def raw(self, bundle_id: str, observation_point: str) -> bytes | None:
        for snapshot in self._repo.snapshots(bundle_id):
            if snapshot.observation_point == observation_point:
                return snapshot.cbor
        return None

    # ----- auditoria para as experiências ---------------------------------

    def audit(self, game_id: str) -> dict[str, Any] | None:
        game = self._repo.find_game(game_id)
        if game is None:
            return None
        applied = Counter(
            event.reference
            for kind in (EventKind.MOVE_APPLIED, EventKind.MOVE_PLAYED)
            for event in self._repo.events_for_game(game_id, kind)
        )
        rejections = Counter(
            event.detail.get("reason")
            for event in self._repo.events_for_game(game_id, EventKind.MESSAGE_REJECTED)
        )
        moves = self._repo.moves(game_id)
        return {
            "game_id": game_id,
            "status": game.status.value,
            "fen": game.current_fen,
            "last_applied_seq": game.last_applied_seq,
            "applications_per_move": {move.move_id: applied.get(move.move_id, 0) for move in moves},
            "moves": [
                {
                    "seq": move.seq,
                    "move_id": move.move_id,
                    "origin": move.origin.value,
                    "uci": move.uci,
                    "delivery_state": move.delivery_state.value if move.delivery_state else None,
                    "applied_ms": move.applied_ms,
                    "acked_ms": move.acked_ms,
                    "applied_from_bundle": move.applied_from_bid,
                }
                for move in moves
            ],
            "duplicates_detected": self._repo.count_events(game_id, EventKind.DUPLICATE_DETECTED),
            "implicit_acks": self._repo.count_events(game_id, EventKind.IMPLICIT_ACK),
            "rejections": dict(rejections),
            "transmissions": [
                {
                    "bundle_id": item.bundle_id,
                    "message_key": str(item.message_key),
                    "attempt": item.attempt,
                    "reason": item.reason.value,
                    "submitted_ms": item.submitted_ms,
                    "creation_ms": item.creation_ms,
                    "lifetime_ms": item.lifetime_ms,
                    "payload_bytes": item.payload_bytes,
                }
                for item in self._repo.transmissions_for_game(game_id)
            ],
            "receptions": [
                {
                    "bundle_id": item.bundle_id,
                    "kind": item.kind,
                    "reference": item.reference,
                    "seq": item.seq,
                    "decision": item.decision,
                    "reason": item.reason,
                    "received_ms": item.received_ms,
                    "creation_ms": item.creation_ms,
                    "payload_bytes": len(item.payload),
                }
                for item in self._repo.receptions_for_game(game_id)
            ],
            "awaiting_ack": [
                move.move_id for move in moves if move.delivery_state is DeliveryState.AWAITING_ACK
            ],
        }


def event_to_dict(event: EventRecord) -> dict[str, Any]:
    return {
        "event_id": event.event_id,
        "ts_ms": event.ts_ms,
        "kind": event.kind.value,
        "game_id": event.game_id,
        "reference": event.reference,
        "bundle_id": event.bundle_id,
        "detail": event.detail,
    }


def _payload_text(
    transmission: TransmissionRecord | None,
    reception: ReceptionRecord | None,
    repository: GameRepository,
) -> str | None:
    if reception is not None:
        payload = reception.payload
    elif transmission is not None:
        record = repository.find_outbox(transmission.message_key)
        payload = record.payload if record else None
    else:
        return None
    if payload is None:
        return None
    try:
        return payload.decode("utf-8")
    except UnicodeDecodeError:
        return None
