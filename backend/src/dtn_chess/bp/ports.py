"""Contratos entre a aplicação e o Bundle Protocol Agent local.

O serviço de jogo depende apenas destas interfaces. A implementação real é
``Dtn7Adapter`` (API WebSocket/HTTP do dtn7-rs); os testes unitários usam um
duplo em ``tests/unit``. Nenhum duplo existe no código de produção.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Protocol

from dtn_chess.bp.identity import BundleId


class BpaError(RuntimeError):
    """Falha ao comunicar com o BPA local."""


class BpaUnavailableError(BpaError):
    """O BPA local não respondeu (ligação recusada, fechada ou sem resposta a tempo)."""


class BpaRejectedError(BpaError):
    """O BPA local respondeu, mas recusou o pedido."""


# Restrição do BundlePack do dtn7-rs para entradas sem bundle (só metadados).
DELETED_CONSTRAINT = "Deleted"


@dataclass(frozen=True)
class SubmissionReceipt:
    """Confirmação de submissão local: o BPA construiu e aceitou o bundle.

    Não prova encaminhamento nem entrega; essa prova é o ACK remoto.
    """

    bundle_id: BundleId
    payload_bytes: int


@dataclass(frozen=True)
class Delivery:
    """Bundle entregue pelo BPA local ao endpoint da aplicação."""

    bundle_id: BundleId
    source: str
    destination: str
    lifetime_ms: int
    payload: bytes
    cbor: bytes
    """Bytes do bundle tal como o BPA os resserializou no momento da entrega."""


@dataclass(frozen=True)
class StoredBundle:
    bundle_id: str
    constraints: frozenset[str]

    @property
    def held(self) -> bool:
        """Falso para as lápides: o dtn7-rs guarda os metadados de um bundle já
        encaminhado ou entregue, com a restrição ``Deleted``, para reconhecer
        duplicados. Só os restantes estão de facto armazenados no nó."""
        return DELETED_CONSTRAINT not in self.constraints


DeliveryHandler = Callable[[Delivery], Awaitable[None]]


class BundleSubmitter(Protocol):
    async def submit(self, destination: str, payload: bytes, lifetime_ms: int) -> SubmissionReceipt:
        """Pede ao BPA local que construa e envie um bundle com este payload."""
        ...


class BundleCapturer(Protocol):
    async def capture(self, bundle_id: str) -> bytes | None:
        """Bytes do bundle no armazenamento local, se ainda lá estiver."""
        ...


class LocalStoreReader(Protocol):
    async def stored_bundles(self) -> list[StoredBundle]:
        """Bundles no armazenamento do BPA local, com as restrições de processamento."""
        ...
