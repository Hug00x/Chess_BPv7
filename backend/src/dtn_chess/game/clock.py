"""Relógio injetável: os testes controlam o tempo sem esperar."""

from __future__ import annotations

import time
from typing import Protocol

NS_PER_MS = 1_000_000


class Clock(Protocol):
    def now_ms(self) -> int:
        """Instante atual em milissegundos desde a época Unix."""
        ...


class SystemClock:
    def now_ms(self) -> int:
        return time.time_ns() // NS_PER_MS
