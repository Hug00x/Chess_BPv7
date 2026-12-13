"""Regras de xadrez (python-chess) isoladas atrás de uma interface pequena.

Convenção de FEN acordada entre os dois backends: ``chess.Board.fen()`` com as
opções por omissão do python-chess (casa en passant só quando a captura é legal).
Ambos os lados usam esta mesma função, pelo que o FEN é comparável byte a byte.
"""

from __future__ import annotations

from dataclasses import dataclass

import chess

from dtn_chess.protocol.colors import Color

INITIAL_FEN = chess.STARTING_FEN


class IllegalMoveError(ValueError):
    """Jogada ilegal ou mal formada na posição dada."""


@dataclass(frozen=True)
class GameOutcome:
    result: str
    termination: str


@dataclass(frozen=True)
class AppliedMove:
    uci: str
    san: str
    fen_after: str
    outcome: GameOutcome | None


class ChessRules:
    """Validação e aplicação de jogadas UCI sobre posições FEN."""

    def apply(self, fen_before: str, uci: str) -> AppliedMove:
        board = self._board(fen_before)
        try:
            move = chess.Move.from_uci(uci)
        except chess.InvalidMoveError as error:
            raise IllegalMoveError(f"Notação UCI inválida: {uci}") from error
        if move not in board.legal_moves:
            raise IllegalMoveError(f"Jogada ilegal na posição atual: {uci}")
        san = board.san(move)
        board.push(move)
        return AppliedMove(uci=move.uci(), san=san, fen_after=board.fen(), outcome=_outcome(board))

    def legal_moves(self, fen: str) -> list[str]:
        """Jogadas legais em UCI (as promoções aparecem uma vez por peça)."""
        return sorted(move.uci() for move in self._board(fen).legal_moves)

    def checked_king_square(self, fen: str) -> str | None:
        """Casa do rei do lado a jogar quando está em xeque (ex.: ``"e1"``)."""
        board = self._board(fen)
        if not board.is_check():
            return None
        square = board.king(board.turn)
        return chess.square_name(square) if square is not None else None

    def side_to_move(self, fen: str) -> Color:
        return Color.WHITE if self._board(fen).turn == chess.WHITE else Color.BLACK

    def is_valid_fen(self, fen: str) -> bool:
        try:
            self._board(fen)
        except IllegalMoveError:
            return False
        return True

    @staticmethod
    def _board(fen: str) -> chess.Board:
        try:
            board = chess.Board(fen)
        except ValueError as error:
            raise IllegalMoveError(f"FEN inválido: {fen}") from error
        if not board.is_valid():
            raise IllegalMoveError(f"Posição impossível: {fen}")
        return board


def _outcome(board: chess.Board) -> GameOutcome | None:
    outcome = board.outcome(claim_draw=False)
    if outcome is None:
        return None
    return GameOutcome(result=outcome.result(), termination=outcome.termination.name.lower())
