"""Cores dos jogadores e relação com a sequência global de meios-lances."""

from __future__ import annotations

from enum import StrEnum

# A sequência global começa em 1: as brancas jogam as sequências ímpares.
FIRST_SEQ = 1
WHITE_SEQ_PARITY = FIRST_SEQ % 2


class Color(StrEnum):
    WHITE = "white"
    BLACK = "black"

    @property
    def opponent(self) -> Color:
        return Color.BLACK if self is Color.WHITE else Color.WHITE


def color_for_seq(seq: int) -> Color:
    """Cor do jogador que faz o meio-lance ``seq`` (1 = brancas, 2 = pretas, ...)."""
    if seq < FIRST_SEQ:
        raise ValueError(f"Sequência de jogada inválida: {seq}")
    return Color.WHITE if seq % 2 == WHITE_SEQ_PARITY else Color.BLACK
