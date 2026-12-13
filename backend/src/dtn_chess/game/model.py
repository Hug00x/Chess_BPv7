"""Estados e decisões da máquina de estados da aplicação.

Os nomes distinguem deliberadamente identidade lógica (game_id, move_id, seq)
de identidade de transporte (bundle ID BPv7 = origem + creation timestamp).
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum


class GameStatus(StrEnum):
    AWAITING_PEER = "awaiting_peer"
    """new_game enviado; o adversário ainda não confirmou."""
    ACTIVE = "active"
    FINISHED = "finished"
    SUPERSEDED = "superseded"
    """Substituída por uma partida mais recente (iniciada por qualquer dos lados)."""


class MoveOrigin(StrEnum):
    LOCAL = "local"
    REMOTE = "remote"


class DeliveryState(StrEnum):
    """Estado de confirmação de uma mensagem enviada por este nó."""

    AWAITING_ACK = "awaiting_ack"
    """«Sem ACK ainda»."""
    ACKED = "acked"
    IMPLICITLY_ACKED = "implicitly_acked"
    """Confirmada pela jogada seguinte válida do adversário (ACK perdido/atrasado)."""


class MessageKind(StrEnum):
    """Tipo de mensagem guardada na outbox, com a chave que a identifica."""

    NEW_GAME = "new_game"
    MOVE = "move"
    ACK_NEW_GAME = "ack_new_game"
    ACK_MOVE = "ack_move"
    TEST_RAW = "test_raw"
    """Bytes arbitrários enviados pela instrumentação de testes (T4c)."""


class TransmissionReason(StrEnum):
    INITIAL = "initial"
    MANUAL_RESEND = "manual_resend"
    DUPLICATE_REACK = "duplicate_reack"
    RECOVERY = "recovery"
    """Reenvio de uma mensagem persistida mas nunca aceite pelo BPA (ex.: reinício)."""
    TEST_HOOK = "test_hook"


class IncomingDecision(StrEnum):
    APPLIED = "applied"
    BUNDLE_ALREADY_PROCESSED = "bundle_already_processed"
    """O mesmo bundle (mesmo ID BPv7) voltou a ser entregue; nada a fazer."""
    DUPLICATE_REACKED = "duplicate_reacked"
    GAME_ACCEPTED = "game_accepted"
    GAME_DUPLICATE_REACKED = "game_duplicate_reacked"
    ACK_ACCEPTED = "ack_accepted"
    ACK_DUPLICATE = "ack_duplicate"
    REJECTED = "rejected"


class RejectionReason(StrEnum):
    MALFORMED_PAYLOAD = "malformed_payload"
    WRONG_SOURCE = "wrong_source"
    UNKNOWN_GAME = "unknown_game"
    STALE_GAME = "stale_game"
    OLDER_THAN_CURRENT_GAME = "older_than_current_game"
    PLAYER_MISMATCH = "player_mismatch"
    UNSUPPORTED_POSITION = "unsupported_position"
    GAME_FINISHED = "game_finished"
    CONFLICT = "conflict"
    FUTURE_SEQ = "future_seq"
    WRONG_TURN = "wrong_turn"
    FEN_BEFORE_MISMATCH = "fen_before_mismatch"
    ILLEGAL_MOVE = "illegal_move"
    FEN_AFTER_MISMATCH = "fen_after_mismatch"
    ACK_UNKNOWN_REFERENCE = "ack_unknown_reference"
    ACK_FEN_MISMATCH = "ack_fen_mismatch"


class EventKind(StrEnum):
    """Eventos registados no log local (SQLite) e enviados ao frontend."""

    GAME_CREATED = "game_created"
    GAME_ACCEPTED = "game_accepted"
    GAME_CONFIRMED = "game_confirmed"
    GAME_SUPERSEDED = "game_superseded"
    GAME_FINISHED = "game_finished"
    MOVE_PLAYED = "move_played"
    MOVE_APPLIED = "move_applied"
    BUNDLE_SUBMITTED = "bundle_submitted"
    BUNDLE_SUBMIT_FAILED = "bundle_submit_failed"
    BUNDLE_DELIVERED = "bundle_delivered"
    ACK_RECEIVED = "ack_received"
    ACK_DUPLICATE = "ack_duplicate"
    IMPLICIT_ACK = "implicit_ack"
    DUPLICATE_DETECTED = "duplicate_detected"
    MESSAGE_REJECTED = "message_rejected"
    ACK_TIMEOUT = "ack_timeout"
    BPA_STORE_ADDED = "bpa_store_added"
    BPA_STORE_REMOVED = "bpa_store_removed"
    BPA_CONNECTION = "bpa_connection"
    TEST_HOOK = "test_hook"


@dataclass(frozen=True)
class OutboxKey:
    """Chave estável de uma mensagem a (re)transmitir."""

    kind: MessageKind
    reference: str
    """game_id para new_game/ack_new_game; move_id para move/ack_move."""

    def __str__(self) -> str:
        return f"{self.kind.value}:{self.reference}"

    @classmethod
    def parse(cls, text: str) -> OutboxKey:
        kind, separator, reference = text.partition(":")
        if not separator or not reference:
            raise ValueError(f"Chave de mensagem inválida: {text}")
        return cls(MessageKind(kind), reference)
