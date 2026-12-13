"""Descodificação BPv7 com bundles reais produzidos pelo dtn7-rs (tests/fixtures)."""

from __future__ import annotations

import itertools
from pathlib import Path

import pytest

from dtn_chess.bp import crc
from dtn_chess.bp.codec import BlockType, BundleDecodeError, decode_bundle
from dtn_chess.bp.dtn7 import SENT_REPLY_PATTERN, parse_store_entry
from dtn_chess.bp.identity import (
    DTN_EPOCH_UNIX_MS,
    BundleId,
    dtn_ms_to_iso,
    dtn_ms_to_unix_ms,
)

FIXTURES = Path(__file__).parents[1] / "fixtures"
DELIVERED = FIXTURES / "bundle-earth-moon-delivered.cbor"
RELAY_STORED = FIXTURES / "bundle-relay-stored.cbor"
CRC_CHECK_INPUT = b"123456789"


def test_crc_algorithms_match_reference_check_values():
    # Valores de verificação publicados para CRC-16/X-25 e CRC-32C (iSCSI).
    assert crc.crc16_x25(CRC_CHECK_INPUT) == 0x906E
    assert crc.crc32c(CRC_CHECK_INPUT) == 0xE3069283


def test_real_delivered_bundle_structure():
    bundle = decode_bundle(DELIVERED.read_bytes())
    assert bundle.bundle_id == "dtn://earth/lab-850382387585-0"
    assert (bundle.source, bundle.destination) == ("dtn://earth/lab", "dtn://moon/lab")
    assert bundle.report_to == "dtn://earth/lab"
    assert bundle.lifetime_ms == 300_000
    titles = [block.title for block in bundle.blocks]
    assert titles == ["Primary Block", "Previous Node Block", "Payload Block"]
    previous_node = bundle.blocks[1]
    assert previous_node.block_type == BlockType.PREVIOUS_NODE
    assert {f.name: f.value for f in previous_node.fields}["previous_node"] == "dtn://relay/"
    assert bundle.payload.startswith(b'{"type": "probe"')


def test_block_spans_cover_every_byte_between_array_markers():
    data = DELIVERED.read_bytes()
    bundle = decode_bundle(data)
    spans = [block.span for block in bundle.blocks]
    assert spans[0].start == 1, "byte 0 é o início do array indefinido (0x9f)"
    for current, following in itertools.pairwise(spans):
        assert current.end == following.start
    assert spans[-1].end == len(data) - 1, "último byte é a marca de fim (0xff)"


@pytest.mark.parametrize("path", [DELIVERED, RELAY_STORED], ids=["entregue", "relay"])
def test_crcs_written_by_the_bpa_verify(path):
    bundle = decode_bundle(path.read_bytes())
    primary, previous_node, payload = bundle.blocks
    assert primary.crc.crc_type is crc.CrcType.CRC32C and primary.crc.verified is True
    assert payload.crc.verified is True
    assert previous_node.crc.crc_type is crc.CrcType.NONE and previous_node.crc.verified is None
    assert bundle.all_crcs_verified


def test_corrupted_payload_fails_crc_verification():
    data = bytearray(DELIVERED.read_bytes())
    payload_span = decode_bundle(bytes(data)).blocks[-1].span
    data[payload_span.start + 10] ^= 0x01
    corrupted = decode_bundle(bytes(data))
    assert corrupted.blocks[-1].crc.verified is False
    assert corrupted.blocks[0].crc.verified is True
    assert not corrupted.all_crcs_verified


def test_truncated_or_foreign_bytes_are_rejected():
    data = DELIVERED.read_bytes()
    with pytest.raises(BundleDecodeError):
        decode_bundle(data[:-1])
    with pytest.raises(BundleDecodeError):
        decode_bundle(b"")
    with pytest.raises(BundleDecodeError):
        decode_bundle(b"\xa1\x01\x02")


def test_bundle_id_parsing_and_dtn_epoch():
    parsed = BundleId.parse("dtn://earth/chess-850382670687-3")
    assert parsed == BundleId("dtn://earth/chess", 850382670687, 3)
    assert str(parsed) == "dtn://earth/chess-850382670687-3"
    assert dtn_ms_to_unix_ms(0) == DTN_EPOCH_UNIX_MS
    assert dtn_ms_to_iso(0) == "2000-01-01T00:00:00.000Z"
    with pytest.raises(ValueError):
        BundleId.parse("dtn://earth/chess")


def test_dtn7_reply_and_store_formats():
    match = SENT_REPLY_PATTERN.fullmatch(
        "200 Sent bundle dtn://earth/chess-850382670687-0 with 64 bytes"
    )
    assert match and match[1] == "dtn://earth/chess-850382670687-0" and match[2] == "64"
    entry = parse_store_entry("dtn://earth/chess-1-0 {DispatchPending, ForwardPending}")
    assert entry.bundle_id == "dtn://earth/chess-1-0"
    assert entry.constraints == frozenset({"DispatchPending", "ForwardPending"})
    assert parse_store_entry("dtn://earth/chess-1-0 {}").constraints == frozenset()


def test_tombstones_left_by_dtn7_are_not_held_bundles():
    held = parse_store_entry("dtn://earth/chess-1-0 {DispatchPending, ForwardPending}")
    tombstone = parse_store_entry("dtn://earth/chess-1-0 {Deleted, LocalEndpoint}")
    assert held.held is True
    assert tombstone.held is False
