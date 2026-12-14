"""Bundles reconstruídos a partir do fio: pcap -> TCP -> TCPCLv4.

A captura é real (tcpdump no relay, evidence/1-transporte/network-r3); os casos de
TCP fora de ordem e retransmissões usam uma sessão TCPCLv4 montada à mão com
um bundle real lá dentro.
"""

from __future__ import annotations

import struct
from pathlib import Path

import pytest

from dtn_chess.bp.codec import decode_bundle
from dtn_chess.bp.wire import (
    SEQUENCE_SPACE,
    TCP_SYN,
    TCPCL_PORT,
    PcapParser,
    TcpclCapture,
    TcpSegment,
    WireFormatError,
    WireTap,
)

FIXTURES = Path(__file__).parents[1] / "fixtures"
CAPTURE = (FIXTURES / "relay-network-r3.pcap").read_bytes()
DELIVERED = (FIXTURES / "bundle-earth-moon-delivered.cbor").read_bytes()
EARTH, RELAY_TO_EARTH = "172.30.71.2", "172.30.71.3"
RELAY_TO_MOON, MOON = "172.30.72.2", "172.30.72.3"
BUNDLES_IN_CAPTURE = 10
CLIENT_PORT = 40_000
SEGMENT_BYTES = 48


def test_every_transfer_in_the_capture_is_a_valid_bundle() -> None:
    bundles = WireTap().feed(CAPTURE)

    assert len(bundles) == BUNDLES_IN_CAPTURE
    for bundle in bundles:
        decoded = decode_bundle(bundle.data)
        assert decoded.all_crcs_verified
        assert decoded.size_bytes == len(bundle.data)


def test_tcpcl_framing_of_each_transfer_is_counted() -> None:
    # Uma mensagem XFER_SEGMENT com START|END e sem extensões (RFC 9174, 5.2.2):
    # tipo 1 B, flags 1 B, transfer id 8 B, comprimento das extensões 4 B, comprimento 8 B.
    single_segment_header = 1 + 1 + 8 + 4 + 8

    for bundle in WireTap().feed(CAPTURE):
        assert bundle.message_bytes == len(bundle.data) + single_segment_header


def test_each_hop_carries_the_previous_node_of_that_hop() -> None:
    hops = [(item.src, item.dst, decode_bundle(item.data)) for item in WireTap().feed(CAPTURE)]
    first = hops[0][2].bundle_id

    path = [
        (src, dst, decoded.previous_node)
        for src, dst, decoded in hops
        if decoded.bundle_id == first
    ]

    assert path == [
        (EARTH, RELAY_TO_EARTH, "dtn://earth/"),
        (RELAY_TO_MOON, MOON, "dtn://relay/"),
    ]


def test_last_hop_carries_the_bytes_the_destination_delivered() -> None:
    assert DELIVERED in [bundle.data for bundle in WireTap().feed(CAPTURE)]


def test_stream_fed_in_small_chunks_gives_the_same_bundles() -> None:
    whole = WireTap().feed(CAPTURE)
    tap = WireTap()

    chunked = [b for i in range(0, len(CAPTURE), 7) for b in tap.feed(CAPTURE[i : i + 7])]

    assert [b.data for b in chunked] == [b.data for b in whole]


def test_sessions_open_before_the_capture_are_adopted_at_a_message_boundary() -> None:
    segments = PcapParser().feed(CAPTURE)
    everything = WireTap().feed(CAPTURE)
    cutoff_ms = everything[1].ts_ms  # a captura «começa» depois dos dois primeiros saltos
    late = [s for s in segments if s.ts_ms > cutoff_ms and not s.flags & TCP_SYN]
    capture = TcpclCapture()

    adopted = [bundle for segment in late for bundle in capture.feed(segment)]

    assert [b.data for b in adopted] == [b.data for b in everything if b.ts_ms > cutoff_ms]


def test_out_of_order_segments_are_reassembled() -> None:
    syn, data = _session_segments(_tcpcl_session(DELIVERED))
    capture = TcpclCapture()

    found = [bundle for segment in [syn, *reversed(data)] for bundle in capture.feed(segment)]

    assert [bundle.data for bundle in found] == [DELIVERED]


def test_retransmitted_segments_do_not_duplicate_the_bundle() -> None:
    syn, data = _session_segments(_tcpcl_session(DELIVERED))
    capture = TcpclCapture()

    found = [bundle for segment in [syn, *data, *data] for bundle in capture.feed(segment)]

    assert [bundle.data for bundle in found] == [DELIVERED]


def test_sequence_numbers_wrap_around() -> None:
    syn, data = _session_segments(_tcpcl_session(DELIVERED), isn=SEQUENCE_SPACE - SEGMENT_BYTES)
    capture = TcpclCapture()

    found = [bundle for segment in [syn, *data] for bundle in capture.feed(segment)]

    assert [bundle.data for bundle in found] == [DELIVERED]


@pytest.mark.parametrize(
    ("header", "message"),
    [
        (b"not a pcap at all, really....", "pcap clássico"),
        (struct.pack("<IHHiIII", 0xA1B2C3D4, 2, 4, 0, 0, 65535, 147), "não suportado"),
    ],
)
def test_unsupported_captures_are_refused(header: bytes, message: str) -> None:
    with pytest.raises(WireFormatError, match=message):
        PcapParser().feed(header)


# ----- sessão TCPCLv4 sintética (RFC 9174) ------------------------------------


def _tcpcl_session(bundle: bytes) -> bytes:
    """Cabeçalho de contacto, SESS_INIT, KEEPALIVE e o bundle em dois segmentos TCPCL."""
    contact = b"dtn!" + bytes([4, 0])
    node_id = b"dtn://earth/"
    sess_init = struct.pack(">BHQQH", 0x07, 30, 1 << 20, 1 << 20, len(node_id)) + node_id
    sess_init += struct.pack(">I", 0)
    half = len(bundle) // 2
    start = struct.pack(">BBQIQ", 0x01, 0x02, 7, 0, half) + bundle[:half]
    end = struct.pack(">BBQQ", 0x01, 0x01, 7, len(bundle) - half) + bundle[half:]
    return contact + sess_init + b"\x04" + start + end


def _session_segments(stream: bytes, *, isn: int = 1_000) -> tuple[TcpSegment, list[TcpSegment]]:
    def segment(ts_ms: float, seq: int, flags: int, payload: bytes) -> TcpSegment:
        return TcpSegment(
            ts_ms, EARTH, CLIENT_PORT, RELAY_TO_EARTH, TCPCL_PORT, seq, flags, payload
        )

    syn = segment(0.0, isn, TCP_SYN, b"")
    data = [
        segment(
            float(index + 1),
            (isn + 1 + offset) % SEQUENCE_SPACE,
            0,
            stream[offset : offset + SEGMENT_BYTES],
        )
        for index, offset in enumerate(range(0, len(stream), SEGMENT_BYTES))
    ]
    return syn, data
