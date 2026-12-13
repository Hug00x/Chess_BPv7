"""Tempo DTN e identidade BPv7 de um bundle (RFC 9171, 4.2.6 e 4.2.7).

Um bundle é identificado pela origem, pelo creation timestamp (tempo DTN em ms
desde 2000-01-01T00:00:00Z) e pelo número de sequência desse timestamp.
O dtn7-rs representa-o como texto ``<origem>-<tempo_dtn>-<sequência>``
(``bp7::Bundle::id``), acrescentando ``-<offset>`` só em fragmentos.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime

# Segundos entre a época Unix (1970) e a época DTN (2000-01-01T00:00:00Z).
DTN_EPOCH_UNIX_S = 946_684_800
MS_PER_S = 1_000
DTN_EPOCH_UNIX_MS = DTN_EPOCH_UNIX_S * MS_PER_S

BUNDLE_ID_FIELDS = 3
"""origem, tempo DTN, sequência (fragmentação desativada pelo BPA: MUST_NOT_FRAGMENT)."""


def dtn_ms_to_unix_ms(dtn_ms: int) -> int:
    return dtn_ms + DTN_EPOCH_UNIX_MS


def unix_ms_to_dtn_ms(unix_ms: int) -> int:
    return unix_ms - DTN_EPOCH_UNIX_MS


def dtn_ms_to_iso(dtn_ms: int) -> str:
    instant = datetime.fromtimestamp(dtn_ms_to_unix_ms(dtn_ms) / MS_PER_S, tz=UTC)
    return instant.isoformat(timespec="milliseconds").replace("+00:00", "Z")


@dataclass(frozen=True)
class BundleId:
    source: str
    dtn_time_ms: int
    sequence: int

    @classmethod
    def parse(cls, text: str) -> BundleId:
        parts = text.rsplit("-", BUNDLE_ID_FIELDS - 1)
        if len(parts) != BUNDLE_ID_FIELDS or not parts[1].isdigit() or not parts[2].isdigit():
            raise ValueError(f"ID de bundle não reconhecido: {text!r}")
        return cls(source=parts[0], dtn_time_ms=int(parts[1]), sequence=int(parts[2]))

    @property
    def creation_unix_ms(self) -> int:
        return dtn_ms_to_unix_ms(self.dtn_time_ms)

    def __str__(self) -> str:
        return f"{self.source}-{self.dtn_time_ms}-{self.sequence}"
