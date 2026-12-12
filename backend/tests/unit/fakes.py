"""Duplos de teste (só para testes unitários; nunca usados no modo real).

``InMemoryLink`` substitui o BPA: cada submissão gera um ID de bundle novo e fica
"em trânsito" até o teste decidir entregá-la, duplicá-la, atrasá-la ou perdê-la.
Isto permite reproduzir de forma determinística os casos T4 do protocolo.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from dtn_chess.bp.identity import BundleId, unix_ms_to_dtn_ms
from dtn_chess.bp.ports import BpaUnavailableError, Delivery, SubmissionReceipt
from dtn_chess.game.clock import Clock
from dtn_chess.game.inbound import PlayerIdentity
from dtn_chess.game.journal import Journal
from dtn_chess.game.model import IncomingDecision
from dtn_chess.game.service import GameService
from dtn_chess.protocol.colors import Color
from dtn_chess.protocol.messages import decode_message
from dtn_chess.protocol.rules import ChessRules
from dtn_chess.storage.database import IN_MEMORY, Database
from dtn_chess.storage.repository import EventRecord, GameRepository

EARTH_EID = "dtn://earth/chess"
MOON_EID = "dtn://moon/chess"
START_MS = 1_797_000_000_000
DEFAULT_LIFETIME_MS = 300_000
ACK_TIMEOUT_S = 30.0
FAKE_CBOR = b"\x9f\xff"


class FakeClock(Clock):
    def __init__(self, start_ms: int = START_MS) -> None:
        self.value = start_ms

    def now_ms(self) -> int:
        return self.value

    def advance(self, delta_ms: int) -> None:
        self.value += delta_ms


@dataclass
class InMemoryLink:
    clock: FakeClock
    in_flight: list[Delivery] = field(default_factory=list)
    available: bool = True
    _sequence: int = 0

    def endpoint(self, local_eid: str) -> LinkEndpoint:
        return LinkEndpoint(self, local_eid)

    def take(self, destination: str) -> list[Delivery]:
        taken = [item for item in self.in_flight if item.destination == destination]
        self.in_flight = [item for item in self.in_flight if item.destination != destination]
        return taken

    def next_sequence(self) -> int:
        self._sequence += 1
        return self._sequence


@dataclass
class LinkEndpoint:
    link: InMemoryLink
    local_eid: str

    async def submit(self, destination: str, payload: bytes, lifetime_ms: int) -> SubmissionReceipt:
        if not self.link.available:
            raise BpaUnavailableError("BPA de teste indisponível")
        bundle_id = BundleId(
            self.local_eid, unix_ms_to_dtn_ms(self.link.clock.now_ms()), self.link.next_sequence()
        )
        self.link.in_flight.append(
            Delivery(
                bundle_id=bundle_id,
                source=self.local_eid,
                destination=destination,
                lifetime_ms=lifetime_ms,
                payload=payload,
                cbor=FAKE_CBOR,
            )
        )
        return SubmissionReceipt(bundle_id=bundle_id, payload_bytes=len(payload))

    async def capture(self, bundle_id: str) -> bytes | None:
        return None


class RecordingListener:
    def __init__(self) -> None:
        self.events: list[EventRecord] = []

    def on_events(self, events: list[EventRecord]) -> None:
        self.events.extend(events)


@dataclass
class Player:
    service: GameService
    repository: GameRepository
    listener: RecordingListener
    eid: str

    @property
    def game(self):
        return self.repository.current_game()


def make_player(
    link: InMemoryLink,
    clock: FakeClock,
    *,
    local_eid: str,
    remote_eid: str,
    color: Color,
    database: Database | None = None,
) -> Player:
    repository = GameRepository(database or Database(IN_MEMORY))
    journal = Journal(repository, clock)
    listener = RecordingListener()
    journal.subscribe(listener)
    endpoint = link.endpoint(local_eid)
    service = GameService(
        repository=repository,
        rules=ChessRules(),
        submitter=endpoint,
        capturer=endpoint,
        identity=PlayerIdentity(local_eid=local_eid, remote_eid=remote_eid, local_color=color),
        journal=journal,
        clock=clock,
        default_lifetime_ms=DEFAULT_LIFETIME_MS,
        ack_timeout_s=ACK_TIMEOUT_S,
    )
    return Player(service=service, repository=repository, listener=listener, eid=local_eid)


async def deliver(link: InMemoryLink, player: Player) -> list[IncomingDecision]:
    """Entrega ao jogador tudo o que está em trânsito para ele, pela ordem de envio."""
    return [await player.service.handle_delivery(item) for item in link.take(player.eid)]


def message_types(deliveries: list[Delivery]) -> list[str]:
    return [decode_message(item.payload).type for item in deliveries]
