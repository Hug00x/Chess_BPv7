"""Mensagens da aplicação transportadas no Payload Block dos bundles.

Cada mensagem é um objeto JSON UTF-8 versionado. A codificação é determinística
(chaves ordenadas, sem espaços), pelo que um reenvio da mesma jogada lógica
transporta exatamente os mesmos bytes num bundle novo. O BPv7 não interpreta
estes bytes; só o backend do jogador os valida.
"""

from __future__ import annotations

import hashlib
import json
from enum import StrEnum
from typing import Annotated, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    NonNegativeInt,
    PositiveInt,
    StrictInt,
    TypeAdapter,
    ValidationError,
    field_validator,
    model_validator,
)

from dtn_chess.protocol.colors import Color, color_for_seq

SCHEMA_VERSION = 1

# O ACK de uma partida nova refere-se à posição inicial, antes da primeira jogada.
GAME_START_SEQ = 0

GAME_ID_PATTERN = r"^g-[0-9A-Za-z-]{1,48}$"
DTN_EID_PATTERN = r"^dtn://[A-Za-z0-9._-]+/[A-Za-z0-9._~-]*$"
UCI_PATTERN = r"^[a-h][1-8][a-h][1-8][qrbn]?$"
FEN_PATTERN = r"^[pnbrqkPNBRQK1-8/]{15,71} [wb] (?:-|[KQkq]{1,4}) (?:-|[a-h][36]) \d{1,4} \d{1,4}$"

GameId = Annotated[str, Field(pattern=GAME_ID_PATTERN)]
Eid = Annotated[str, Field(pattern=DTN_EID_PATTERN)]
Uci = Annotated[str, Field(pattern=UCI_PATTERN)]
Fen = Annotated[str, Field(pattern=FEN_PATTERN)]


class ProtocolError(ValueError):
    """Payload que não é uma mensagem válida do protocolo da aplicação."""


class MessageType(StrEnum):
    NEW_GAME = "new_game"
    MOVE = "move"
    ACK = "ack"


class AckSubject(StrEnum):
    NEW_GAME = "new_game"
    MOVE = "move"


def make_move_id(game_id: str, seq: int) -> str:
    """Identidade lógica de uma jogada, estável entre reenvios."""
    return f"{game_id}:{seq}"


class _Message(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)

    # StrictInt em vez de Literal[1]: um Literal aceitaria `true`, porque True == 1.
    schema_version: StrictInt

    @field_validator("schema_version")
    @classmethod
    def _known_schema_version(cls, value: int) -> int:
        if value != SCHEMA_VERSION:
            raise ValueError(f"Versão de esquema {value} não suportada (esperada {SCHEMA_VERSION})")
        return value


class NewGameMessage(_Message):
    type: Literal["new_game"]
    game_id: GameId
    created_ms: NonNegativeInt
    white_eid: Eid
    black_eid: Eid
    initial_fen: Fen

    @model_validator(mode="after")
    def _distinct_players(self) -> NewGameMessage:
        if self.white_eid == self.black_eid:
            raise ValueError("As brancas e as pretas têm de ser endpoints diferentes")
        return self

    @classmethod
    def create(
        cls, *, game_id: str, created_ms: int, white_eid: str, black_eid: str, initial_fen: str
    ) -> NewGameMessage:
        return cls(
            schema_version=SCHEMA_VERSION,
            type=MessageType.NEW_GAME.value,
            game_id=game_id,
            created_ms=created_ms,
            white_eid=white_eid,
            black_eid=black_eid,
            initial_fen=initial_fen,
        )

    def eid_for(self, color: Color) -> str:
        return self.white_eid if color is Color.WHITE else self.black_eid


class MoveMessage(_Message):
    type: Literal["move"]
    game_id: GameId
    move_id: str
    seq: PositiveInt
    player: Color
    move: Uci
    fen_before: Fen
    fen_after: Fen

    @model_validator(mode="after")
    def _consistent_identity(self) -> MoveMessage:
        if self.move_id != make_move_id(self.game_id, self.seq):
            raise ValueError("move_id não corresponde a game_id:seq")
        if self.player is not color_for_seq(self.seq):
            raise ValueError("A cor do jogador não corresponde à paridade de seq")
        return self

    @classmethod
    def create(
        cls, *, game_id: str, seq: int, move: str, fen_before: str, fen_after: str
    ) -> MoveMessage:
        return cls(
            schema_version=SCHEMA_VERSION,
            type=MessageType.MOVE.value,
            game_id=game_id,
            move_id=make_move_id(game_id, seq),
            seq=seq,
            player=color_for_seq(seq),
            move=move,
            fen_before=fen_before,
            fen_after=fen_after,
        )


class AckMessage(_Message):
    type: Literal["ack"]
    game_id: GameId
    subject: AckSubject
    move_id: str | None
    seq: NonNegativeInt
    fen_applied: Fen

    @model_validator(mode="after")
    def _consistent_reference(self) -> AckMessage:
        if self.subject is AckSubject.NEW_GAME:
            if self.seq != GAME_START_SEQ or self.move_id is not None:
                raise ValueError("O ACK de new_game usa seq 0 e move_id nulo")
        elif self.move_id != make_move_id(self.game_id, self.seq) or self.seq == GAME_START_SEQ:
            raise ValueError("O ACK de uma jogada tem de referir game_id:seq com seq >= 1")
        return self

    @classmethod
    def for_move(cls, move: MoveMessage) -> AckMessage:
        return cls(
            schema_version=SCHEMA_VERSION,
            type=MessageType.ACK.value,
            game_id=move.game_id,
            subject=AckSubject.MOVE,
            move_id=move.move_id,
            seq=move.seq,
            fen_applied=move.fen_after,
        )

    @classmethod
    def for_new_game(cls, game: NewGameMessage) -> AckMessage:
        return cls(
            schema_version=SCHEMA_VERSION,
            type=MessageType.ACK.value,
            game_id=game.game_id,
            subject=AckSubject.NEW_GAME,
            move_id=None,
            seq=GAME_START_SEQ,
            fen_applied=game.initial_fen,
        )


Message = Annotated[NewGameMessage | MoveMessage | AckMessage, Field(discriminator="type")]
_MESSAGE_ADAPTER: TypeAdapter[Message] = TypeAdapter(Message)


def encode_message(message: NewGameMessage | MoveMessage | AckMessage) -> bytes:
    """Serialização canónica: JSON UTF-8 com chaves ordenadas e sem espaços."""
    document = message.model_dump(mode="json")
    return json.dumps(document, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode(
        "utf-8"
    )


def decode_message(payload: bytes) -> NewGameMessage | MoveMessage | AckMessage:
    try:
        payload.decode("utf-8")
        return _MESSAGE_ADAPTER.validate_json(payload)
    except UnicodeDecodeError as error:
        raise ProtocolError("Payload não é UTF-8") from error
    except ValidationError as error:
        raise ProtocolError(_summarize(error)) from error


def content_digest(message: NewGameMessage | MoveMessage | AckMessage) -> str:
    """SHA-256 da serialização canónica; compara conteúdo entre reenvios."""
    return hashlib.sha256(encode_message(message)).hexdigest()


def _summarize(error: ValidationError) -> str:
    problems = [
        f"{'.'.join(str(part) for part in item['loc']) or 'mensagem'}: {item['msg']}"
        for item in error.errors()
    ]
    return "; ".join(problems)
