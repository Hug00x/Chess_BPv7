"""Estado observado do laboratório: armazenamentos, contactos, eventos dos BPAs e
bytes de cada salto no fio.

Nunca transporta jogadas nem altera o estado de uma partida. Serve apenas para
a interface mostrar onde está cada bundle (Terra, satélite ou Lua) e que bytes
passaram em cada ligação.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
from collections import deque
from dataclasses import dataclass, field
from typing import Any

from dtn_chess.bp.codec import BundleDecodeError, DecodedBundle, decode_bundle
from dtn_chess.bp.identity import dtn_ms_to_unix_ms
from dtn_chess.bp.inspection import inspect_bytes
from dtn_chess.bp.wire import TCPCL_PORT, WireBundle, WireFormatError, WireTap
from dtn_chess.game.clock import Clock
from dtn_chess.telemetry.lab import ContactAction, ContactPair, DockerLab, LabError
from dtn_chess.telemetry.logparse import BpaEventKind, BpaLogEvent, parse_line

LOGGER = logging.getLogger(__name__)

LAB_NODES = ("earth", "relay", "moon")
# O relay é o único nó que vê as duas ligações: é aí que se captura o TCPCL.
CAPTURE_NODE = "relay"
EVENT_HISTORY = 400
FACTS_CACHE = 512
WIRE_CACHE = 512
STORE_POLL_INTERVAL_S = 1.0
CONTACT_POLL_INTERVAL_S = 1.5
CONTAINER_RETRY_S = 2.0
SUBSCRIBER_QUEUE = 512
ON_WIRE_EVENT = "on_wire"
BYTES_ON_THE_WIRE = "bytes_no_fio_tcpclv4"
# Eventos do log que mudam o conteúdo do armazenamento: leitura imediata.
STORE_CHANGING = frozenset(
    {
        BpaEventKind.SUBMITTED,
        BpaEventKind.RECEIVED,
        BpaEventKind.FORWARDED,
        BpaEventKind.DELIVERED,
        BpaEventKind.EXPIRED,
        BpaEventKind.REMOVED,
        BpaEventKind.WAITING,
    }
)
APP_MESSAGE_FIELDS = ("type", "game_id", "seq", "move", "subject", "move_id")


@dataclass
class StoredEntry:
    constraints: list[str]
    first_seen_ms: int


@dataclass
class NodeState:
    reachable: bool = False
    container: str | None = None
    store: dict[str, StoredEntry] = field(default_factory=dict)


@dataclass(frozen=True)
class WireHop:
    """Uma transferência TCPCLv4 completa: os bytes exatos de um salto."""

    sender: str | None  # serviço do Compose; None se o IP não for de um nó conhecido
    receiver: str | None
    captured_ms: int
    sender_eid: str | None  # Previous Node Block deste salto
    cbor: bytes

    @property
    def link(self) -> str:
        return f"{self.sender or '?'}-{self.receiver or '?'}"


class LabObserver:
    def __init__(self, lab: DockerLab, clock: Clock, *, contact_control: bool) -> None:
        self._lab = lab
        self._clock = clock
        self.contact_control = contact_control
        self._nodes = {name: NodeState() for name in LAB_NODES}
        self._contacts: dict[str, str] = {}
        self._contacts_error: str | None = None
        self._facts: dict[str, dict[str, Any]] = {}
        self._wire: dict[str, list[WireHop]] = {}
        self._addresses: dict[str, str] = {}
        self._capturing = False
        self._events: deque[dict[str, Any]] = deque(maxlen=EVENT_HISTORY)
        self._subscribers: set[asyncio.Queue[dict[str, Any]]] = set()
        self._store_wakeups = {name: asyncio.Event() for name in LAB_NODES}

    # ----- leitura ---------------------------------------------------------

    def snapshot(self) -> dict[str, Any]:
        return {
            "server_time_ms": self._clock.now_ms(),
            "contact_control": self.contact_control,
            "capturing": self._capturing,
            "contacts": dict(self._contacts),
            "contacts_error": self._contacts_error,
            "nodes": {
                name: {
                    "reachable": state.reachable,
                    "store": [
                        {
                            "bundle_id": bundle_id,
                            "constraints": entry.constraints,
                            "first_seen_ms": entry.first_seen_ms,
                            **self._facts.get(bundle_id, {}),
                        }
                        for bundle_id, entry in sorted(state.store.items())
                    ],
                }
                for name, state in self._nodes.items()
            },
            "events": list(self._events),
        }

    def observations(self, bundle_id: str) -> list[dict[str, Any]]:
        """Bytes de cada salto em que o bundle foi visto no fio, por ordem de passagem."""
        return [
            {
                "observation_point": f"link:{hop.link}",
                "node_eid": hop.sender_eid or "",
                "captured_ms": hop.captured_ms,
                "bytes_origin": BYTES_ON_THE_WIRE,
                "link": {"from": hop.sender, "to": hop.receiver},
                **inspect_bytes(hop.cbor),
            }
            for hop in self._wire.get(bundle_id, [])
        ]

    def connect(self) -> asyncio.Queue[dict[str, Any]]:
        queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue(maxsize=SUBSCRIBER_QUEUE)
        self._subscribers.add(queue)
        return queue

    def disconnect(self, queue: asyncio.Queue[dict[str, Any]]) -> None:
        self._subscribers.discard(queue)

    # ----- ciclo de observação ----------------------------------------------

    async def run(self, stop: asyncio.Event) -> None:
        tasks = [asyncio.create_task(self._follow(node, stop)) for node in LAB_NODES]
        tasks += [asyncio.create_task(self._poll_store(node, stop)) for node in LAB_NODES]
        tasks.append(asyncio.create_task(self._poll_contacts(stop)))
        tasks.append(asyncio.create_task(self._capture(stop)))
        try:
            await stop.wait()
        finally:
            for task in tasks:
                task.cancel()
            for task in tasks:
                with contextlib.suppress(asyncio.CancelledError):
                    await task

    async def set_contact(self, pair: ContactPair, action: ContactAction) -> str:
        """Abre ou fecha um contacto emulado (iptables nos contentores, via contact.sh)."""
        observed = await self._lab.set_contact(pair, action)
        await self.refresh_contacts()
        return observed

    async def refresh_contacts(self) -> None:
        try:
            contacts = await self._lab.contacts()
            error = None
        except (LabError, ValueError) as failure:
            contacts, error = {}, str(failure)
        if contacts != self._contacts or error != self._contacts_error:
            self._contacts, self._contacts_error = contacts, error
            self._broadcast_state()

    async def _follow(self, node: str, stop: asyncio.Event) -> None:
        while not stop.is_set():
            container = await self._container(node)
            if container is None:
                await _sleep_or_stop(stop, CONTAINER_RETRY_S)
                continue
            try:
                async for line in self._lab.follow_logs(container):
                    event = parse_line(node, line)
                    if event is not None:
                        self._on_log_event(event)
            except OSError as error:
                LOGGER.warning("Logs de %s indisponíveis: %s", node, error)
            self._nodes[node].container = None
            await _sleep_or_stop(stop, CONTAINER_RETRY_S)

    async def _capture(self, stop: asyncio.Event) -> None:
        """Segue o TCPCL no relay; cada transferência completa é um salto observado."""
        while not stop.is_set():
            container = await self._container(CAPTURE_NODE)
            if container is None:
                await _sleep_or_stop(stop, CONTAINER_RETRY_S)
                continue
            tap = WireTap(TCPCL_PORT)
            try:
                await self._refresh_addresses()
                self._set_capturing(True)
                async for chunk in self._lab.capture(container, TCPCL_PORT):
                    for bundle in tap.feed(chunk):
                        if not {bundle.src, bundle.dst} <= self._addresses.keys():
                            await self._refresh_addresses()
                        self._on_wire(bundle)
            except (LabError, WireFormatError, OSError) as error:
                LOGGER.warning("Captura no %s indisponível: %s", CAPTURE_NODE, error)
            self._set_capturing(False)
            await _sleep_or_stop(stop, CONTAINER_RETRY_S)

    async def _refresh_addresses(self) -> None:
        try:
            self._addresses = await self._lab.addresses(await self._lab.containers())
        except (LabError, ValueError) as error:
            LOGGER.warning("Endereços dos contentores indisponíveis: %s", error)

    async def _poll_store(self, node: str, stop: asyncio.Event) -> None:
        wakeup = self._store_wakeups[node]
        while not stop.is_set():
            await self._refresh_store(node)
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(wakeup.wait(), STORE_POLL_INTERVAL_S)
            wakeup.clear()

    async def _poll_contacts(self, stop: asyncio.Event) -> None:
        while not stop.is_set():
            await self.refresh_contacts()
            await _sleep_or_stop(stop, CONTACT_POLL_INTERVAL_S)

    async def _refresh_store(self, node: str) -> None:
        state = self._nodes[node]
        container = await self._container(node)
        try:
            if container is None:
                raise LabError(f"Contentor {node} não está em execução")
            entries = await self._lab.store(container)
        except LabError:
            if state.reachable or state.store:
                state.reachable, state.store = False, {}
                self._broadcast_state()
            return
        now = self._clock.now_ms()
        current = {
            entry.bundle_id: StoredEntry(
                constraints=sorted(entry.constraints),
                first_seen_ms=state.store[entry.bundle_id].first_seen_ms
                if entry.bundle_id in state.store
                else now,
            )
            for entry in entries
        }
        for bundle_id in current.keys() - self._facts.keys():
            await self._learn(container, bundle_id)
        changed = not state.reachable or _store_view(current) != _store_view(state.store)
        state.reachable, state.store = True, current
        if changed:
            self._broadcast_state()

    async def _learn(self, container: str, bundle_id: str) -> None:
        """Descodifica o bundle armazenado uma vez (lifetime, EIDs e mensagem)."""
        cbor = await self._lab.download(container, bundle_id)
        if cbor is None:
            return
        try:
            self._remember_facts(decode_bundle(cbor))
        except BundleDecodeError as error:
            self._facts[bundle_id] = {"decode_error": str(error)}

    def _remember_facts(self, decoded: DecodedBundle) -> None:
        if decoded.bundle_id in self._facts:
            return
        _evict_oldest(self._facts, FACTS_CACHE)
        creation_ms = dtn_ms_to_unix_ms(decoded.creation_dtn_ms)
        self._facts[decoded.bundle_id] = {
            "source": decoded.source,
            "destination": decoded.destination,
            "creation_ms": creation_ms,
            "lifetime_ms": decoded.lifetime_ms,
            "expires_ms": creation_ms + decoded.lifetime_ms,
            "size_bytes": decoded.size_bytes,
            "message": _summarize_payload(decoded.payload),
        }

    async def _container(self, node: str) -> str | None:
        state = self._nodes[node]
        if state.container is None:
            try:
                state.container = (await self._lab.containers()).get(node)
            except LabError as error:
                LOGGER.warning("Docker indisponível: %s", error)
                return None
        return state.container

    def _on_log_event(self, event: BpaLogEvent) -> None:
        document = event.as_dict()
        if event.bundle_id and event.bundle_id in self._facts:
            document["message"] = self._facts[event.bundle_id].get("message")
        self._record_event(document)
        if event.kind in STORE_CHANGING:
            self._store_wakeups[event.node].set()

    def _on_wire(self, bundle: WireBundle) -> None:
        try:
            decoded = decode_bundle(bundle.data)
        except BundleDecodeError as error:
            LOGGER.warning("Transferência TCPCL que não é um bundle válido: %s", error)
            return
        self._remember_facts(decoded)
        hop = WireHop(
            sender=self._addresses.get(bundle.src),
            receiver=self._addresses.get(bundle.dst),
            captured_ms=round(bundle.ts_ms),
            sender_eid=decoded.previous_node,
            cbor=bundle.data,
        )
        if decoded.bundle_id not in self._wire:
            _evict_oldest(self._wire, WIRE_CACHE)
        self._wire.setdefault(decoded.bundle_id, []).append(hop)
        self._record_event(
            {
                "node": hop.sender,
                "ts_ms": hop.captured_ms,
                "kind": ON_WIRE_EVENT,
                "bundle_id": decoded.bundle_id,
                "detail": {
                    "from": hop.sender,
                    "to": hop.receiver,
                    "bytes": len(bundle.data),
                    "transfer_id": bundle.transfer_id,
                    "crc_ok": decoded.all_crcs_verified,
                },
                "line": (
                    f"TCPCLv4 {bundle.src} -> {bundle.dst}: transferência {bundle.transfer_id}, "
                    f"{len(bundle.data)} bytes"
                ),
                "message": self._facts[decoded.bundle_id].get("message"),
            }
        )

    def _record_event(self, document: dict[str, Any]) -> None:
        self._events.append(document)
        self._publish({"type": "event", "event": document})

    def _set_capturing(self, capturing: bool) -> None:
        if capturing != self._capturing:
            self._capturing = capturing
            self._broadcast_state()

    def _broadcast_state(self) -> None:
        self._publish({"type": "state", "snapshot": self.snapshot()})

    def _publish(self, message: dict[str, Any]) -> None:
        for queue in list(self._subscribers):
            if queue.full():
                # Cliente lento: descarta o mais antigo; o próximo «state» repõe tudo.
                queue.get_nowait()
            queue.put_nowait(message)


def _store_view(store: dict[str, StoredEntry]) -> dict[str, list[str]]:
    return {bundle_id: entry.constraints for bundle_id, entry in store.items()}


def _evict_oldest(cache: dict[str, Any], capacity: int) -> None:
    while len(cache) >= capacity:
        cache.pop(next(iter(cache)))


def _summarize_payload(payload: bytes | None) -> dict[str, Any] | None:
    """Resumo da mensagem da aplicação, só para etiquetar o bundle na interface."""
    if payload is None:
        return None
    try:
        document = json.loads(payload)
    except (UnicodeDecodeError, json.JSONDecodeError):
        return None
    if not isinstance(document, dict):
        return None
    return {name: document[name] for name in APP_MESSAGE_FIELDS if name in document}


async def _sleep_or_stop(stop: asyncio.Event, delay_s: float) -> None:
    with contextlib.suppress(TimeoutError):
        await asyncio.wait_for(stop.wait(), delay_s)
