from __future__ import annotations

import json

import pytest

from dtn_chess.protocol.colors import Color, color_for_seq
from dtn_chess.protocol.messages import (
    GAME_START_SEQ,
    AckMessage,
    MoveMessage,
    NewGameMessage,
    ProtocolError,
    content_digest,
    decode_message,
    encode_message,
)
from dtn_chess.protocol.rules import INITIAL_FEN, ChessRules, IllegalMoveError

GAME_ID = "g-20261212T120000-ab12"
AFTER_E4 = "rnbqkbnr/pppppppp/8/8/4P3/8/PPPP1PPP/RNBQKBNR b KQkq - 0 1"


def move_e4() -> MoveMessage:
    return MoveMessage.create(
        game_id=GAME_ID, seq=1, move="e2e4", fen_before=INITIAL_FEN, fen_after=AFTER_E4
    )


def test_encoding_is_canonical_and_round_trips():
    message = move_e4()
    payload = encode_message(message)
    assert payload == encode_message(move_e4())
    assert b" " not in payload.split(b'"fen')[0]
    assert list(json.loads(payload)) == sorted(json.loads(payload))
    assert decode_message(payload) == message
    assert content_digest(message) == content_digest(decode_message(payload))


def test_documented_move_schema_fields():
    document = json.loads(encode_message(move_e4()))
    assert document == {
        "schema_version": 1,
        "type": "move",
        "game_id": GAME_ID,
        "move_id": f"{GAME_ID}:1",
        "seq": 1,
        "player": "white",
        "move": "e2e4",
        "fen_before": INITIAL_FEN,
        "fen_after": AFTER_E4,
    }


@pytest.mark.parametrize(
    "mutation, reason",
    [
        ({"schema_version": 2}, "versão desconhecida"),
        ({"schema_version": True}, "booleano não é inteiro em modo estrito"),
        ({"move_id": "g-x:9"}, "move_id incoerente"),
        ({"player": "black"}, "cor incoerente com seq ímpar"),
        ({"seq": 0}, "seq tem de ser positivo"),
        ({"move": "e2e9"}, "UCI inválido"),
        ({"fen_after": "isto não é FEN"}, "FEN inválido"),
        ({"extra": 1}, "campos desconhecidos são recusados"),
    ],
)
def test_invalid_move_documents_are_rejected(mutation, reason):
    document = json.loads(encode_message(move_e4()))
    document.update(mutation)
    with pytest.raises(ProtocolError):
        decode_message(json.dumps(document).encode())


def test_non_utf8_and_non_json_payloads_are_rejected():
    with pytest.raises(ProtocolError):
        decode_message(b"\xff\xfe")
    with pytest.raises(ProtocolError):
        decode_message(b"not json")
    with pytest.raises(ProtocolError):
        decode_message(b'{"type":"teleport","schema_version":1}')


def test_ack_invariants():
    ack = AckMessage.for_move(move_e4())
    assert ack.move_id == f"{GAME_ID}:1" and ack.fen_applied == AFTER_E4
    game = NewGameMessage.create(
        game_id=GAME_ID,
        created_ms=1,
        white_eid="dtn://earth/chess",
        black_eid="dtn://moon/chess",
        initial_fen=INITIAL_FEN,
    )
    game_ack = AckMessage.for_new_game(game)
    assert game_ack.seq == GAME_START_SEQ and game_ack.move_id is None
    bad = json.loads(encode_message(game_ack))
    bad["seq"] = 3
    with pytest.raises(ProtocolError):
        decode_message(json.dumps(bad).encode())


def test_new_game_requires_distinct_players():
    with pytest.raises(ValueError):
        NewGameMessage.create(
            game_id=GAME_ID,
            created_ms=1,
            white_eid="dtn://earth/chess",
            black_eid="dtn://earth/chess",
            initial_fen=INITIAL_FEN,
        )


def test_sequence_parity_defines_the_player():
    assert [color_for_seq(seq) for seq in (1, 2, 3, 4)] == [
        Color.WHITE,
        Color.BLACK,
        Color.WHITE,
        Color.BLACK,
    ]
    with pytest.raises(ValueError):
        color_for_seq(0)


# ----- regras de xadrez -----------------------------------------------------


def play(moves: list[str]) -> str:
    rules, fen = ChessRules(), INITIAL_FEN
    for uci in moves:
        fen = rules.apply(fen, uci).fen_after
    return fen


def test_castling_both_sides():
    rules = ChessRules()
    fen = play("e2e4 g8f6 e4e5 d7d5 e5d6 d8d6 g1f3 c8g4 f1e2 b8c6".split())
    white = rules.apply(fen, "e1g1")
    assert white.san == "O-O"
    black = rules.apply(white.fen_after, "e8c8")
    assert black.san == "O-O-O"
    assert black.fen_after.split()[2] == "-", "sem direitos de roque depois de rocar"


def test_en_passant_is_legal_and_fen_marks_the_square_only_when_capturable():
    rules = ChessRules()
    fen = play("e2e4 g8f6 e4e5 d7d5".split())
    assert fen.split()[3] == "d6"
    capture = rules.apply(fen, "e5d6")
    assert capture.san == "exd6"
    assert "p" not in capture.fen_after.split()[0].split("/")[3]
    # Sem peão adversário ao lado, o duplo avanço não gera casa en passant no FEN.
    assert rules.apply(INITIAL_FEN, "e2e4").fen_after.split()[3] == "-"


def test_promotion_requires_piece_and_produces_queen():
    rules = ChessRules()
    fen = play("h2h4 g7g5 h4g5 h7h6 g5h6 f8g7 h6g7 g8f6".split())
    with pytest.raises(IllegalMoveError):
        rules.apply(fen, "g7h8")
    promoted = rules.apply(fen, "g7h8q")
    assert promoted.san == "gxh8=Q+"
    assert promoted.fen_after.startswith("rnbqk2Q/")


def test_illegal_and_malformed_moves_raise():
    rules = ChessRules()
    with pytest.raises(IllegalMoveError):
        rules.apply(INITIAL_FEN, "e2e5")
    with pytest.raises(IllegalMoveError):
        rules.apply(INITIAL_FEN, "zz99")
    with pytest.raises(IllegalMoveError):
        rules.apply("not a fen", "e2e4")


def test_checkmate_outcome_is_reported():
    rules = ChessRules()
    fen = play("f2f3 e7e5 g2g4".split())
    mate = rules.apply(fen, "d8h4")
    assert mate.outcome is not None
    assert (mate.outcome.result, mate.outcome.termination) == ("0-1", "checkmate")


def test_legal_moves_and_check_square_for_the_interface():
    rules = ChessRules()
    opening = rules.legal_moves(INITIAL_FEN)
    assert len(opening) == 20 and "e2e4" in opening and "g1f3" in opening
    assert rules.checked_king_square(INITIAL_FEN) is None

    fen = INITIAL_FEN
    for uci in ["f2f3", "e7e5", "g2g4", "d8h4"]:
        fen = rules.apply(fen, uci).fen_after
    assert rules.checked_king_square(fen) == "e1"
    assert rules.legal_moves(fen) == [], "xeque-mate: sem jogadas legais"


def test_promotion_is_listed_once_per_piece():
    rules = ChessRules()
    fen = "8/P7/8/8/8/8/8/k6K w - - 0 1"
    promotions = [uci for uci in rules.legal_moves(fen) if uci.startswith("a7a8")]
    assert sorted(promotions) == ["a7a8b", "a7a8n", "a7a8q", "a7a8r"]
