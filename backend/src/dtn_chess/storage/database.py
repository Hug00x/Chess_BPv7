"""Ligação SQLite, esquema e transações explícitas.

Cada caso de uso que altera o estado corre dentro de ``Database.transaction()``:
a aplicação de uma jogada, o registo de deduplicação e o ACK a enviar ficam
gravados atomicamente (ou nada fica gravado).
"""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

SCHEMA_VERSION = 1
IN_MEMORY = ":memory:"
# Espera máxima por um lock do SQLite antes de falhar, em segundos.
BUSY_TIMEOUT_S = 5.0

SCHEMA = """
CREATE TABLE games (
    game_id          TEXT PRIMARY KEY,
    created_ms       INTEGER NOT NULL,
    initiator_eid    TEXT    NOT NULL,
    white_eid        TEXT    NOT NULL,
    black_eid        TEXT    NOT NULL,
    initial_fen      TEXT    NOT NULL,
    current_fen      TEXT    NOT NULL,
    last_applied_seq INTEGER NOT NULL DEFAULT 0,
    status           TEXT    NOT NULL,
    result           TEXT,
    termination      TEXT,
    confirmed_ms     INTEGER,
    is_current       INTEGER NOT NULL DEFAULT 0 CHECK (is_current IN (0, 1))
);
CREATE UNIQUE INDEX games_single_current ON games(is_current) WHERE is_current = 1;

CREATE TABLE moves (
    game_id          TEXT    NOT NULL REFERENCES games(game_id),
    seq              INTEGER NOT NULL CHECK (seq >= 1),
    move_id          TEXT    NOT NULL UNIQUE,
    origin           TEXT    NOT NULL,
    player           TEXT    NOT NULL,
    uci              TEXT    NOT NULL,
    san              TEXT    NOT NULL,
    fen_before       TEXT    NOT NULL,
    fen_after        TEXT    NOT NULL,
    content_sha256   TEXT    NOT NULL,
    applied_ms       INTEGER NOT NULL,
    applied_from_bid TEXT,
    delivery_state   TEXT,
    acked_ms         INTEGER,
    PRIMARY KEY (game_id, seq)
);

CREATE TABLE outbox (
    message_key TEXT PRIMARY KEY,
    kind        TEXT    NOT NULL,
    game_id     TEXT    NOT NULL REFERENCES games(game_id),
    payload     BLOB    NOT NULL,
    created_ms  INTEGER NOT NULL
);

CREATE TABLE transmissions (
    bundle_id     TEXT PRIMARY KEY,
    message_key   TEXT    NOT NULL REFERENCES outbox(message_key),
    attempt       INTEGER NOT NULL CHECK (attempt >= 1),
    reason        TEXT    NOT NULL,
    submitted_ms  INTEGER NOT NULL,
    creation_ms   INTEGER NOT NULL,
    lifetime_ms   INTEGER NOT NULL,
    payload_bytes INTEGER NOT NULL,
    UNIQUE (message_key, attempt)
);

CREATE TABLE receptions (
    bundle_id   TEXT PRIMARY KEY,
    src_eid     TEXT    NOT NULL,
    received_ms INTEGER NOT NULL,
    creation_ms INTEGER,
    lifetime_ms INTEGER,
    kind        TEXT,
    game_id     TEXT,
    reference   TEXT,
    seq         INTEGER,
    decision    TEXT    NOT NULL,
    reason      TEXT,
    detail      TEXT,
    payload     BLOB    NOT NULL
);

CREATE TABLE bundle_snapshots (
    snapshot_id       INTEGER PRIMARY KEY AUTOINCREMENT,
    bundle_id         TEXT    NOT NULL,
    observation_point TEXT    NOT NULL,
    node_eid          TEXT    NOT NULL,
    captured_ms       INTEGER NOT NULL,
    cbor              BLOB    NOT NULL,
    UNIQUE (bundle_id, observation_point)
);

CREATE TABLE events (
    event_id  INTEGER PRIMARY KEY AUTOINCREMENT,
    ts_ms     INTEGER NOT NULL,
    kind      TEXT    NOT NULL,
    game_id   TEXT,
    reference TEXT,
    bundle_id TEXT,
    detail    TEXT    NOT NULL DEFAULT '{}'
);
CREATE INDEX events_by_game ON events(game_id, event_id);

CREATE TABLE settings (
    name  TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
"""


class Database:
    """Uma ligação SQLite usada apenas a partir do ciclo de eventos do backend."""

    def __init__(self, path: Path | str) -> None:
        target = str(path)
        if target != IN_MEMORY:
            Path(target).parent.mkdir(parents=True, exist_ok=True)
        self._connection = sqlite3.connect(
            target, timeout=BUSY_TIMEOUT_S, isolation_level=None, check_same_thread=False
        )
        self._connection.row_factory = sqlite3.Row
        self._connection.execute("PRAGMA foreign_keys = ON")
        if target != IN_MEMORY:
            self._connection.execute("PRAGMA journal_mode = WAL")
            self._connection.execute("PRAGMA synchronous = FULL")
        self._depth = 0
        self._migrate()

    @property
    def connection(self) -> sqlite3.Connection:
        return self._connection

    @contextmanager
    def transaction(self) -> Iterator[sqlite3.Connection]:
        """Transação atómica; transações aninhadas juntam-se à exterior."""
        if self._depth:
            self._depth += 1
            try:
                yield self._connection
            finally:
                self._depth -= 1
            return
        self._connection.execute("BEGIN IMMEDIATE")
        self._depth = 1
        try:
            yield self._connection
        except BaseException:
            self._connection.execute("ROLLBACK")
            raise
        else:
            self._connection.execute("COMMIT")
        finally:
            self._depth = 0

    def close(self) -> None:
        self._connection.close()

    def _migrate(self) -> None:
        (version,) = self._connection.execute("PRAGMA user_version").fetchone()
        if version == SCHEMA_VERSION:
            return
        if version != 0:
            raise RuntimeError(
                f"Base de dados com esquema {version}; esperado {SCHEMA_VERSION}. "
                "Usar uma base nova para esta versão."
            )
        # executescript() faria COMMIT implícito; as instruções correm uma a uma
        # para que o esquema inteiro fique numa única transação.
        with self.transaction() as connection:
            for statement in _split_statements(SCHEMA):
                connection.execute(statement)
            connection.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")


def _split_statements(script: str) -> list[str]:
    return [statement.strip() for statement in script.split(";") if statement.strip()]
