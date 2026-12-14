"""Leitura dos logs do dtnd (dtn7-rs v0.22.0, ``RUST_LOG=dtn7=debug``).

Cada linha tem a forma ``<ISO-8601>Z <NÍVEL> <módulo> > <mensagem>``. Só as
mensagens listadas em ``TEMPLATES`` são interpretadas; as restantes são ignoradas.
Os textos foram confirmados nos logs reais guardados em ``evidence/1-transporte``.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum

LINE_PATTERN = re.compile(
    r"^(?P<ts>\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?Z)\s+"
    r"(?P<level>[A-Z]+)\s+(?P<target>\S+)\s+>\s(?P<message>.*)$"
)
# O ID de um bundle é «<origem>-<timestamp DTN>-<sequência>».
BUNDLE_ID = r"(?P<bundle_id>dtn://\S+-\d+-\d+)"
DURATION_PATTERN = re.compile(r"^(?P<value>\d+(?:\.\d+)?)(?P<unit>ns|µs|us|ms|s)$")
MS_PER_UNIT = {"ns": 1e-6, "µs": 1e-3, "us": 1e-3, "ms": 1.0, "s": 1_000.0}


class BpaEventKind(StrEnum):
    SUBMITTED = "submitted"
    """A aplicação local entregou o bundle ao BPA (origem)."""
    RECEIVED = "received"
    """O bundle chegou por um CLA (relay ou destino)."""
    FORWARD_ATTEMPT = "forward_attempt"
    FORWARDED = "forwarded"
    FORWARD_FAILED = "forward_failed"
    WAITING = "waiting"
    """Sem CLA disponível: o bundle fica armazenado à espera de contacto."""
    LOCAL_DELIVERY = "local_delivery"
    DELIVERED = "delivered"
    EXPIRED = "expired"
    """O janitor apagou o bundle por lifetime esgotado."""
    REMOVED = "removed"
    PREVIOUS_NODE_UPDATED = "previous_node_updated"
    SESSION_UP = "session_up"
    SESSION_DOWN = "session_down"


TEMPLATES: tuple[tuple[re.Pattern[str], BpaEventKind], ...] = (
    (re.compile(rf"^Transmission of bundle requested: {BUNDLE_ID}$"), BpaEventKind.SUBMITTED),
    (re.compile(rf"^Received new bundle: {BUNDLE_ID}$"), BpaEventKind.RECEIVED),
    (
        re.compile(rf"^Sending bundle to a CLA: {BUNDLE_ID} (?P<address>\S+) (?P<cla>\S+)$"),
        BpaEventKind.FORWARD_ATTEMPT,
    ),
    (
        re.compile(
            rf"^Bundle send success: id={BUNDLE_ID} dest=(?P<address>\S+) "
            r"cla=(?P<cla>\S+) in (?P<duration>\S+)$"
        ),
        BpaEventKind.FORWARDED,
    ),
    (
        re.compile(
            rf"^Sending bundle {BUNDLE_ID} via (?P<cla>\S+) to (?P<address>\S+) "
            r"\((?P<peer>[^)]+)\) failed after (?P<duration>\S+)$"
        ),
        BpaEventKind.FORWARD_FAILED,
    ),
    (re.compile(rf"^Failed to forward bundle to any CLA: {BUNDLE_ID}$"), BpaEventKind.WAITING),
    (
        re.compile(rf"^Received bundle for local delivery: {BUNDLE_ID}$"),
        BpaEventKind.LOCAL_DELIVERY,
    ),
    (re.compile(rf"^Delivering {BUNDLE_ID}$"), BpaEventKind.DELIVERED),
    (re.compile(rf"^Bundle {BUNDLE_ID} is too old, deleting it$"), BpaEventKind.EXPIRED),
    (re.compile(rf"^Removing bundle {BUNDLE_ID}$"), BpaEventKind.REMOVED),
    (
        re.compile(
            rf"^Previous Node Block was updated: {BUNDLE_ID} (?P<previous>\S+) (?P<current>\S+)$"
        ),
        BpaEventKind.PREVIOUS_NODE_UPDATED,
    ),
    (
        re.compile(r"^Started TCP session for (?P<peer>\S+) @ (?P<address>\S+)"),
        BpaEventKind.SESSION_UP,
    ),
    (
        re.compile(r"^Session terminated for (?P<peer>\S+) \((?P<address>[^)]+)\)"),
        BpaEventKind.SESSION_DOWN,
    ),
)


@dataclass(frozen=True)
class BpaLogEvent:
    node: str
    ts_ms: int
    kind: BpaEventKind
    bundle_id: str | None
    detail: dict[str, str | float] = field(default_factory=dict)
    line: str = ""

    def as_dict(self) -> dict[str, object]:
        return {
            "node": self.node,
            "ts_ms": self.ts_ms,
            "kind": self.kind.value,
            "bundle_id": self.bundle_id,
            "detail": self.detail,
        }


def parse_line(node: str, line: str) -> BpaLogEvent | None:
    """Converte uma linha do dtnd num evento, ou ``None`` se não for relevante."""
    match = LINE_PATTERN.match(line.strip())
    if match is None:
        return None
    message = match["message"].strip()
    for pattern, kind in TEMPLATES:
        found = pattern.match(message)
        if found is None:
            continue
        detail: dict[str, str | float] = {
            name: value for name, value in found.groupdict().items() if name != "bundle_id"
        }
        duration = detail.get("duration")
        if isinstance(duration, str):
            parsed = parse_duration_ms(duration)
            if parsed is not None:
                detail["duration_ms"] = parsed
        return BpaLogEvent(
            node=node,
            ts_ms=parse_timestamp_ms(match["ts"]),
            kind=kind,
            bundle_id=found.groupdict().get("bundle_id"),
            detail=detail,
            line=message,
        )
    return None


def parse_timestamp_ms(text: str) -> int:
    instant = datetime.fromisoformat(text.replace("Z", "+00:00"))
    return round(instant.timestamp() * 1_000)


def parse_duration_ms(text: str) -> float | None:
    """Durações do Rust (``Debug`` de ``Duration``): ``42.9ms``, ``2.1µs``, ``1.5s``."""
    match = DURATION_PATTERN.match(text)
    if match is None:
        return None
    return float(match["value"]) * MS_PER_UNIT[match["unit"]]
