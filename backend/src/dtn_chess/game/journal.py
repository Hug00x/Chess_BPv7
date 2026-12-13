"""Registo de eventos com publicação só depois do commit.

Um evento gravado dentro de uma transação que acaba em rollback nunca chega
ao frontend: o que o jogador vê corresponde sempre ao estado persistido.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any, Protocol

from dtn_chess.game.clock import Clock
from dtn_chess.game.model import EventKind
from dtn_chess.storage.repository import EventRecord, GameRepository


class StateListener(Protocol):
    def on_events(self, events: list[EventRecord]) -> None:
        """Eventos já persistidos, pela ordem em que ocorreram."""
        ...


class Journal:
    def __init__(self, repository: GameRepository, clock: Clock) -> None:
        self._repository = repository
        self._clock = clock
        self._listeners: list[StateListener] = []
        self._in_transaction: list[EventRecord] | None = None
        self._committed: list[EventRecord] = []

    def subscribe(self, listener: StateListener) -> None:
        self._listeners.append(listener)

    @contextmanager
    def transaction(self) -> Iterator[None]:
        if self._in_transaction is not None:
            raise RuntimeError("Transações do journal não podem ser aninhadas")
        pending: list[EventRecord] = []
        self._in_transaction = pending
        try:
            with self._repository.database.transaction():
                yield
        finally:
            self._in_transaction = None
        self._committed.extend(pending)

    def record(
        self,
        kind: EventKind,
        *,
        game_id: str | None = None,
        reference: str | None = None,
        bundle_id: str | None = None,
        **detail: Any,
    ) -> EventRecord:
        event = self._repository.insert_event(
            ts_ms=self._clock.now_ms(),
            kind=kind,
            game_id=game_id,
            reference=reference,
            bundle_id=bundle_id,
            detail=detail,
        )
        target = self._in_transaction if self._in_transaction is not None else self._committed
        target.append(event)
        return event

    def publish(self) -> None:
        if not self._committed:
            return
        events, self._committed = self._committed, []
        for listener in self._listeners:
            listener.on_events(events)
