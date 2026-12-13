"""Ciclos de fundo: armazenamento do BPA local e verificação de timeouts de ACK."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable

from dtn_chess.bp.ports import BpaError, LocalStoreReader, StoredBundle
from dtn_chess.game.service import GameService
from dtn_chess.monitoring.status import BpaStatus

LOGGER = logging.getLogger(__name__)

# Frequência da verificação do «timeout da aplicação» (resolução de 1 s chega).
ACK_TIMEOUT_CHECK_INTERVAL_S = 1.0


async def watch_local_store(
    *,
    reader: LocalStoreReader,
    service: GameService,
    status: BpaStatus,
    interval_s: float,
    stop: asyncio.Event,
    on_change: Callable[[], None],
) -> None:
    """Regista a entrada e a saída de bundles no armazenamento do BPA local.

    A primeira leitura serve de referência e não gera eventos. Um bundle que sai
    do armazenamento foi encaminhado (o dtn7-rs remove-o depois do envio para um
    destino singleton) ou apagado (ex.: lifetime esgotado); o log do BPA distingue.
    """
    known: dict[str, StoredBundle] | None = None
    while not stop.is_set():
        try:
            current = {item.bundle_id: item for item in await reader.stored_bundles()}
        except (BpaError, ValueError) as error:
            if status.store_reachable:
                status.store_reachable = False
                status.last_error = str(error)
                on_change()
        else:
            changed = not status.store_reachable or list(current) != [
                item.bundle_id for item in status.local_store
            ]
            status.store_reachable = True
            status.local_store = list(current.values())
            if known is not None:
                added = [current[bid] for bid in current.keys() - known.keys()]
                removed = sorted(known.keys() - current.keys())
                if added or removed:
                    await service.observe_local_store(added=added, removed=removed)
            known = current
            if changed:
                on_change()
        await sleep_or_stop(stop, interval_s)


async def run_periodically(
    action: Callable[[], Awaitable[None]], interval_s: float, stop: asyncio.Event
) -> None:
    while not stop.is_set():
        try:
            await action()
        except Exception:
            LOGGER.exception("Tarefa periódica falhou")
        await sleep_or_stop(stop, interval_s)


async def sleep_or_stop(stop: asyncio.Event, delay_s: float) -> None:
    try:
        await asyncio.wait_for(stop.wait(), delay_s)
    except TimeoutError:
        return
