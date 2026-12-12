"""Erros dos comandos do jogador local (respondidos ao frontend, nunca ao adversário)."""

from __future__ import annotations


class GameCommandError(Exception):
    """Comando recusado pela máquina de estados; a mensagem é mostrada ao jogador."""


class NoCurrentGameError(GameCommandError):
    def __init__(self) -> None:
        super().__init__("Não existe partida em curso. Iniciar uma partida nova.")


class GameNotConfirmedError(GameCommandError):
    def __init__(self) -> None:
        super().__init__(
            "A partida ainda não foi confirmada pelo adversário (sem ACK do new_game)."
        )


class GameFinishedError(GameCommandError):
    def __init__(self) -> None:
        super().__init__("A partida terminou.")


class NotYourTurnError(GameCommandError):
    def __init__(self) -> None:
        super().__init__("Não é a vez deste jogador.")


class InvalidMoveError(GameCommandError):
    pass


class UnknownMessageError(GameCommandError):
    def __init__(self, key: str) -> None:
        super().__init__(f"Mensagem desconhecida: {key}")


class NotResendableError(GameCommandError):
    pass
