"""Estado observado da ligação ao BPA local (só informativo; não altera a partida)."""

from __future__ import annotations

from dataclasses import dataclass, field

from dtn_chess.bp.dtn7 import RECEIVER_CHANNEL, SENDER_CHANNEL, ConnectionChange
from dtn_chess.bp.ports import StoredBundle


@dataclass
class BpaStatus:
    sender_connected: bool = False
    receiver_connected: bool = False
    store_reachable: bool = False
    last_error: str | None = None
    local_store: list[StoredBundle] = field(default_factory=list)

    def apply(self, change: ConnectionChange) -> bool:
        """Atualiza o estado; devolve True se a ligação mudou."""
        previous = (self.sender_connected, self.receiver_connected)
        if change.channel == SENDER_CHANNEL:
            self.sender_connected = change.connected
        elif change.channel == RECEIVER_CHANNEL:
            self.receiver_connected = change.connected
        if change.error:
            self.last_error = change.error
        return previous != (self.sender_connected, self.receiver_connected)

    def as_dict(self) -> dict[str, object]:
        return {
            "sender_connected": self.sender_connected,
            "receiver_connected": self.receiver_connected,
            "store_reachable": self.store_reachable,
            "last_error": self.last_error,
            "local_store": [
                {"bundle_id": item.bundle_id, "constraints": sorted(item.constraints)}
                for item in self.local_store
            ],
        }
