"""Difusão em tempo real para os browsers ligados ao backend local.

Cada evento persistido é enviado tal como ficou gravado. O estado completo é
reenviado depois de cada alteração, agregando rajadas para não inundar o browser.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
from typing import Any

from dtn_chess.game.view import GameView, event_to_dict
from dtn_chess.storage.repository import EventRecord

LOGGER = logging.getLogger(__name__)

CLIENT_QUEUE_SIZE = 512
# Intervalo mínimo entre dois envios de estado completo (agrega rajadas).
STATE_PUSH_MIN_INTERVAL_S = 0.05


class LiveHub:
    def __init__(self, view: GameView) -> None:
        self._view = view
        self._clients: set[asyncio.Queue[dict[str, Any]]] = set()
        self._dirty = asyncio.Event()
        self._task: asyncio.Task[None] | None = None

    def start(self) -> None:
        self._task = asyncio.create_task(self._push_state_loop())

    async def stop(self) -> None:
        if self._task is not None:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._task

    def connect(self) -> asyncio.Queue[dict[str, Any]]:
        queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue(CLIENT_QUEUE_SIZE)
        self._clients.add(queue)
        return queue

    def disconnect(self, queue: asyncio.Queue[dict[str, Any]]) -> None:
        self._clients.discard(queue)

    def on_events(self, events: list[EventRecord]) -> None:
        self._broadcast({"type": "events", "events": [event_to_dict(event) for event in events]})
        self.state_changed()

    def state_changed(self) -> None:
        self._dirty.set()

    async def _push_state_loop(self) -> None:
        while True:
            await self._dirty.wait()
            self._dirty.clear()
            self._broadcast({"type": "state", "state": self._view.snapshot()})
            await asyncio.sleep(STATE_PUSH_MIN_INTERVAL_S)

    def _broadcast(self, message: dict[str, Any]) -> None:
        for queue in list(self._clients):
            try:
                queue.put_nowait(message)
            except asyncio.QueueFull:
                LOGGER.warning("Cliente lento desligado da difusão em tempo real")
                self._clients.discard(queue)
