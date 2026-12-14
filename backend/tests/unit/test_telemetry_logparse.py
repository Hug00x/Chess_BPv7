"""Interpretação de linhas reais do dtnd (copiadas de evidence/1-transporte)."""

from __future__ import annotations

import pytest

from dtn_chess.telemetry.logparse import (
    BpaEventKind,
    parse_duration_ms,
    parse_line,
    parse_timestamp_ms,
)

BID = "dtn://earth/lab-850382387585-0"
PREFIX = "2026-12-12T09:19:47.631Z INFO  dtn7::core::processing        > "


@pytest.mark.parametrize(
    "message, kind, detail",
    [
        (f"Transmission of bundle requested: {BID}", BpaEventKind.SUBMITTED, {}),
        (f"Received new bundle: {BID}", BpaEventKind.RECEIVED, {}),
        (
            f"Sending bundle to a CLA: {BID} 172.30.72.3:4556 tcp",
            BpaEventKind.FORWARD_ATTEMPT,
            {"address": "172.30.72.3:4556", "cla": "tcp"},
        ),
        (
            f"Bundle send success: id={BID} dest=172.30.72.3:4556 cla=tcp in 42.929648ms",
            BpaEventKind.FORWARDED,
            {"address": "172.30.72.3:4556", "cla": "tcp", "duration_ms": 42.929648},
        ),
        (
            f"Sending bundle {BID} via tcp to 172.30.72.3:4556 (dtn://moon/) failed after 3.1s",
            BpaEventKind.FORWARD_FAILED,
            {"peer": "dtn://moon/", "duration_ms": 3100.0},
        ),
        (f"Failed to forward bundle to any CLA: {BID}", BpaEventKind.WAITING, {}),
        (f"Received bundle for local delivery: {BID}", BpaEventKind.LOCAL_DELIVERY, {}),
        (f"Delivering {BID}", BpaEventKind.DELIVERED, {}),
        (f"Bundle {BID} is too old, deleting it", BpaEventKind.EXPIRED, {}),
        (f"Removing bundle {BID}", BpaEventKind.REMOVED, {}),
        (
            f"Previous Node Block was updated: {BID} dtn://earth/ dtn://relay/",
            BpaEventKind.PREVIOUS_NODE_UPDATED,
            {"previous": "dtn://earth/", "current": "dtn://relay/"},
        ),
    ],
)
def test_known_messages_become_events(message, kind, detail):
    event = parse_line("relay", PREFIX + message)
    assert event is not None
    assert event.kind is kind
    assert event.node == "relay"
    assert event.bundle_id == BID
    for name, value in detail.items():
        assert event.detail[name] == pytest.approx(value) if isinstance(value, float) else value


def test_sessions_carry_the_peer():
    line = (
        "2026-12-12T09:19:47.590Z INFO  dtn7::cla::tcp                > "
        "Started TCP session for dtn://earth/ @ 172.30.71.2:38078 | refuse existing bundles: false"
    )
    event = parse_line("relay", line)
    assert event is not None and event.kind is BpaEventKind.SESSION_UP
    assert event.detail["peer"] == "dtn://earth/"
    assert event.bundle_id is None


@pytest.mark.parametrize(
    "line",
    [
        "2026-12-12T09:19:47.631Z DEBUG dtn7::dtnd::janitor           > running janitor",
        f"2026-12-12T09:19:47.631Z DEBUG dtn7::core::processing > Bundle {BID} is already being "
        "forwarded",
        "linha sem formato do dtnd",
        "",
    ],
)
def test_irrelevant_or_foreign_lines_are_ignored(line):
    assert parse_line("earth", line) is None


def test_timestamps_and_durations():
    assert parse_timestamp_ms("1970-01-01T00:00:01.5Z") == 1_500
    assert parse_duration_ms("2.124µs") == pytest.approx(0.002124)
    assert parse_duration_ms("1.5s") == 1_500.0
    assert parse_duration_ms("n/a") is None
