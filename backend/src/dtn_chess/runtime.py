"""Raiz de composição: cria e liga os componentes de um backend de jogador."""

from __future__ import annotations

import asyncio
import contextlib
from collections.abc import Coroutine
from typing import Any

from dtn_chess.api.live import LiveHub
from dtn_chess.bp.dtn7 import RECEIVER_CHANNEL, ConnectionChange, Dtn7Adapter
from dtn_chess.game.clock import SystemClock
from dtn_chess.game.inbound import PlayerIdentity
from dtn_chess.game.journal import Journal
from dtn_chess.game.service import GameService
from dtn_chess.game.view import GameView
from dtn_chess.monitoring.status import BpaStatus
from dtn_chess.monitoring.tasks import (
    ACK_TIMEOUT_CHECK_INTERVAL_S,
    run_periodically,
    watch_local_store,
)
from dtn_chess.protocol.rules import ChessRules
from dtn_chess.settings import Settings
from dtn_chess.storage.database import Database
from dtn_chess.storage.repository import GameRepository


class Runtime:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        clock = SystemClock()
        self.database = Database(settings.database_path)
        repository = GameRepository(self.database)
        journal = Journal(repository, clock)
        self.status = BpaStatus()
        self.adapter = Dtn7Adapter(
            http_url=settings.bpa_http_url,
            ws_url=settings.bpa_ws_url,
            local_eid=settings.local_eid,
            on_connection_change=self._on_connection_change,
        )
        rules = ChessRules()
        self.service = GameService(
            repository=repository,
            rules=rules,
            submitter=self.adapter,
            capturer=self.adapter,
            identity=PlayerIdentity(
                local_eid=settings.local_eid,
                remote_eid=settings.remote_eid,
                local_color=settings.local_color,
            ),
            journal=journal,
            clock=clock,
            default_lifetime_ms=settings.bundle_lifetime_ms,
            ack_timeout_s=settings.ack_timeout_s,
        )
        self.view = GameView(
            service=self.service,
            rules=rules,
            status=self.status,
            clock=clock,
            node_name=settings.node_name,
            telemetry_url=settings.telemetry_url,
            test_hooks_enabled=settings.test_hooks_enabled,
        )
        self.hub = LiveHub(self.view)
        journal.subscribe(self.hub)
        self._stop = asyncio.Event()
        self._tasks: set[asyncio.Task[Any]] = set()

    async def start(self) -> None:
        self.hub.start()
        self._spawn(self.adapter.run_receiver(self.service.handle_delivery, self._stop))
        self._spawn(
            watch_local_store(
                reader=self.adapter,
                service=self.service,
                status=self.status,
                interval_s=self.settings.store_poll_interval_s,
                stop=self._stop,
                on_change=self.hub.state_changed,
            )
        )
        self._spawn(
            run_periodically(
                self.service.check_ack_timeouts, ACK_TIMEOUT_CHECK_INTERVAL_S, self._stop
            )
        )
        self._spawn(self.service.recover_outbox())

    async def stop(self) -> None:
        self._stop.set()
        for task in list(self._tasks):
            task.cancel()
        for task in list(self._tasks):
            with contextlib.suppress(asyncio.CancelledError):
                await task
        await self.hub.stop()
        await self.adapter.close()
        self.database.close()

    def _on_connection_change(self, change: ConnectionChange) -> None:
        if self.status.apply(change):
            self._spawn(
                self.service.record_connection_change(
                    change.channel, change.connected, change.error
                )
            )
            if change.channel == RECEIVER_CHANNEL and change.connected:
                # O BPA (re)arrancou: submeter o que ficou persistido sem transmissão.
                self._spawn(self.service.recover_outbox())
        self.hub.state_changed()

    def _spawn(self, coroutine: Coroutine[Any, Any, Any]) -> None:
        task = asyncio.create_task(coroutine)
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
