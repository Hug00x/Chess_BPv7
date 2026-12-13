"""Bundles no fio: pcap -> IPv4/TCP -> TCPCLv4 (RFC 9174) -> bytes de cada bundle.

Serve para ver os bytes que de facto atravessam cada ligação: o ``tcpdump`` do
relay vê as duas ligações (Terra–satélite e satélite–Lua), e cada transferência
TCPCLv4 completa é um bundle tal como o BPA emissor o serializou para aquele
salto (com o Previous Node Block desse salto).

Os interpretadores são incrementais (recebem bytes e devolvem o que ficou
completo), para servirem tanto um ficheiro .pcap como o fluxo ``tcpdump -w -``.
Só se interpreta o necessário: Ethernet, Linux cooked v1/v2 e IP bruto; IPv4
sem fragmentação; TCP com remontagem por número de sequência.
"""

from __future__ import annotations

import ipaddress
import struct
from dataclasses import dataclass, field

TCPCL_PORT = 4556  # porta IANA do TCPCL (RFC 9174, 9.1)
MS_PER_SECOND = 1_000

# ----- pcap clássico (libpcap) ---------------------------------------------

PCAP_MAGIC_MICROSECONDS = 0xA1B2C3D4
PCAP_MAGIC_NANOSECONDS = 0xA1B23C4D
FRACTIONS_PER_MS = {PCAP_MAGIC_MICROSECONDS: 1_000, PCAP_MAGIC_NANOSECONDS: 1_000_000}
PCAP_MAGIC = struct.Struct("<I")
# magic, versão maior, versão menor, fuso, precisão, snaplen, linktype
PCAP_GLOBAL_HEADER = "IHHiIII"
# segundos, fração de segundo, bytes capturados, bytes no fio
PCAP_RECORD_HEADER = "IIII"
LINKTYPE_INDEX = 6

LINKTYPE_ETHERNET = 1
LINKTYPE_RAW = 101
LINKTYPE_LINUX_SLL = 113
LINKTYPE_LINUX_SLL2 = 276
ETHERTYPE_IPV4 = 0x0800
ETHERTYPE = struct.Struct(">H")


@dataclass(frozen=True)
class LinkLayout:
    header_length: int
    ethertype_offset: int | None  # None: o quadro já começa no cabeçalho IP


LINK_LAYOUTS = {
    LINKTYPE_ETHERNET: LinkLayout(header_length=14, ethertype_offset=12),
    LINKTYPE_RAW: LinkLayout(header_length=0, ethertype_offset=None),
    LINKTYPE_LINUX_SLL: LinkLayout(header_length=16, ethertype_offset=14),
    LINKTYPE_LINUX_SLL2: LinkLayout(header_length=20, ethertype_offset=0),
}

# ----- IPv4 e TCP ----------------------------------------------------------

# versão+IHL, ToS, comprimento total, id, flags+offset, TTL, protocolo, checksum, origem, destino
IPV4_HEADER = struct.Struct(">BBHHHBBH4s4s")
IPV4_VERSION = 4
IP_PROTOCOL_TCP = 6
IPV4_FRAGMENT_BITS = 0x3FFF  # «more fragments» + offset do fragmento
NIBBLE_BITS = 4
LOW_NIBBLE = 0x0F
WORD_BYTES = 4
# porta origem, porta destino, sequência, ack, offset dos dados + flags
TCP_HEADER = struct.Struct(">HHIIH")
TCP_DATA_OFFSET_SHIFT = 12
TCP_FLAGS_MASK = 0x3F
TCP_FIN = 0x01
TCP_SYN = 0x02
TCP_RST = 0x04
SEQUENCE_SPACE = 1 << 32
HALF_SEQUENCE_SPACE = SEQUENCE_SPACE // 2

# ----- TCPCLv4 (RFC 9174, secções 4 a 6) ------------------------------------

CONTACT_MAGIC = b"dtn!"
CONTACT_HEADER = struct.Struct(">4sBB")  # magic, versão, flags
MSG_XFER_SEGMENT = 0x01
MSG_XFER_ACK = 0x02
MSG_XFER_REFUSE = 0x03
MSG_KEEPALIVE = 0x04
MSG_SESS_TERM = 0x05
MSG_MSG_REJECT = 0x06
MSG_SESS_INIT = 0x07
# Mensagens de tamanho fixo: tipo seguido dos campos da RFC 9174.
FIXED_MESSAGE_LENGTH = {
    MSG_XFER_ACK: struct.calcsize(">BBQQ"),  # flags, transfer id, comprimento confirmado
    MSG_XFER_REFUSE: struct.calcsize(">BBQ"),  # razão, transfer id
    MSG_KEEPALIVE: struct.calcsize(">B"),
    MSG_SESS_TERM: struct.calcsize(">BBB"),  # flags, razão
    MSG_MSG_REJECT: struct.calcsize(">BBB"),  # razão, cabeçalho rejeitado
}
# tipo, keepalive, MRU do segmento, MRU da transferência, comprimento do node ID
SESS_INIT_FIXED = struct.Struct(">BHQQH")
XFER_SEGMENT_HEADER = struct.Struct(">BBQ")  # tipo, flags, transfer id
XFER_FLAG_END = 0x01
XFER_FLAG_START = 0x02
U32 = struct.Struct(">I")
U64 = struct.Struct(">Q")


class WireFormatError(ValueError):
    """Captura num formato que este leitor não suporta."""


@dataclass(frozen=True)
class TcpSegment:
    ts_ms: float
    src: str
    sport: int
    dst: str
    dport: int
    seq: int
    flags: int
    payload: bytes

    @property
    def flow(self) -> tuple[str, int, str, int]:
        return (self.src, self.sport, self.dst, self.dport)


@dataclass(frozen=True)
class WireBundle:
    """Um bundle transferido por inteiro numa sessão TCPCLv4."""

    ts_ms: float  # chegada do último segmento da transferência
    src: str
    dst: str
    transfer_id: int
    data: bytes
    message_bytes: int
    """Bytes das mensagens XFER_SEGMENT da transferência, cabeçalhos TCPCL incluídos."""


@dataclass
class _Transfer:
    data: bytearray = field(default_factory=bytearray)
    message_bytes: int = 0


# ----- pcap ----------------------------------------------------------------


@dataclass(frozen=True)
class _PcapFormat:
    fractions_per_ms: int
    link: LinkLayout
    record: struct.Struct


class PcapParser:
    """Recebe bytes de um pcap clássico e devolve os segmentos TCP sobre IPv4."""

    def __init__(self) -> None:
        self._buffer = bytearray()
        self._format: _PcapFormat | None = None

    def feed(self, data: bytes) -> list[TcpSegment]:
        self._buffer += data
        pcap = self._format or self._read_global_header()
        if pcap is None:
            return []
        segments: list[TcpSegment] = []
        while len(self._buffer) >= pcap.record.size:
            seconds, fraction, captured, _on_wire = pcap.record.unpack_from(self._buffer)
            end = pcap.record.size + captured
            if len(self._buffer) < end:
                break
            frame = bytes(self._buffer[pcap.record.size : end])
            del self._buffer[:end]
            ts_ms = seconds * MS_PER_SECOND + fraction / pcap.fractions_per_ms
            segment = _tcp_segment(ts_ms, _ipv4_packet(frame, pcap.link))
            if segment is not None:
                segments.append(segment)
        return segments

    def _read_global_header(self) -> _PcapFormat | None:
        size = struct.calcsize("<" + PCAP_GLOBAL_HEADER)
        if len(self._buffer) < size:
            return None
        for endian in ("<", ">"):
            magic = struct.unpack_from(endian + "I", self._buffer)[0]
            if magic in FRACTIONS_PER_MS:
                break
        else:
            found = PCAP_MAGIC.unpack_from(self._buffer)[0]
            raise WireFormatError(f"Não é um pcap clássico (magic {found:#x})")
        linktype = struct.unpack_from(endian + PCAP_GLOBAL_HEADER, self._buffer)[LINKTYPE_INDEX]
        if linktype not in LINK_LAYOUTS:
            raise WireFormatError(f"Tipo de ligação pcap não suportado: {linktype}")
        del self._buffer[:size]
        self._format = _PcapFormat(
            fractions_per_ms=FRACTIONS_PER_MS[magic],
            link=LINK_LAYOUTS[linktype],
            record=struct.Struct(endian + PCAP_RECORD_HEADER),
        )
        return self._format


def _ipv4_packet(frame: bytes, link: LinkLayout) -> bytes | None:
    if len(frame) < link.header_length:
        return None
    if link.ethertype_offset is not None:
        ethertype = ETHERTYPE.unpack_from(frame, link.ethertype_offset)[0]
        if ethertype != ETHERTYPE_IPV4:
            return None
    return frame[link.header_length :]


def _tcp_segment(ts_ms: float, packet: bytes | None) -> TcpSegment | None:
    if packet is None or len(packet) < IPV4_HEADER.size:
        return None
    version_ihl, _tos, total, _id, fragment, _ttl, protocol, _sum, src, dst = (
        IPV4_HEADER.unpack_from(packet)
    )
    if version_ihl >> NIBBLE_BITS != IPV4_VERSION or protocol != IP_PROTOCOL_TCP:
        return None
    if fragment & IPV4_FRAGMENT_BITS:
        return None  # não há fragmentação IP nas ligações do laboratório
    ip_header = (version_ihl & LOW_NIBBLE) * WORD_BYTES
    tcp = packet[ip_header : total or len(packet)]  # total 0: pacote GSO, usa o capturado
    if len(tcp) < TCP_HEADER.size:
        return None
    sport, dport, seq, _ack, offset_flags = TCP_HEADER.unpack_from(tcp)
    return TcpSegment(
        ts_ms=ts_ms,
        src=str(ipaddress.IPv4Address(src)),
        sport=sport,
        dst=str(ipaddress.IPv4Address(dst)),
        dport=dport,
        seq=seq,
        flags=offset_flags & TCP_FLAGS_MASK,
        payload=bytes(tcp[(offset_flags >> TCP_DATA_OFFSET_SHIFT) * WORD_BYTES :]),
    )


# ----- TCPCLv4 -------------------------------------------------------------


class TcpclStream:
    """Um sentido de uma sessão TCPCLv4: devolve as transferências completas."""

    def __init__(self, src: str, dst: str, *, after_contact: bool = False) -> None:
        self._src = src
        self._dst = dst
        self._buffer = bytearray()
        self._contact_seen = after_contact
        self._broken = False
        self._transfers: dict[int, _Transfer] = {}

    @property
    def aligned(self) -> bool:
        """Tudo o que recebeu formou mensagens completas e válidas."""
        return not self._broken and not self._buffer

    def feed(self, data: bytes, ts_ms: float) -> list[WireBundle]:
        if self._broken:
            return []
        self._buffer += data
        if not self._contact_seen and not self._read_contact_header():
            return []
        completed: list[WireBundle] = []
        while (consumed := self._next_message(ts_ms, completed)) is not None:
            del self._buffer[:consumed]
        return completed

    def _read_contact_header(self) -> bool:
        if len(self._buffer) < CONTACT_HEADER.size:
            return False
        magic, _version, _flags = CONTACT_HEADER.unpack_from(self._buffer)
        if magic != CONTACT_MAGIC:
            self._broken = True  # não é TCPCL (ou a captura começou a meio)
            return False
        del self._buffer[: CONTACT_HEADER.size]
        self._contact_seen = True
        return True

    def _next_message(self, ts_ms: float, completed: list[WireBundle]) -> int | None:
        """Tamanho da mensagem seguinte, se já estiver completa no buffer."""
        if not self._buffer:
            return None
        kind = self._buffer[0]
        if kind in FIXED_MESSAGE_LENGTH:
            size = FIXED_MESSAGE_LENGTH[kind]
            return size if len(self._buffer) >= size else None
        if kind == MSG_SESS_INIT:
            return _sess_init_length(self._buffer)
        if kind == MSG_XFER_SEGMENT:
            return self._xfer_segment(ts_ms, completed)
        self._broken = True
        return None

    def _xfer_segment(self, ts_ms: float, completed: list[WireBundle]) -> int | None:
        buffer = self._buffer
        if len(buffer) < XFER_SEGMENT_HEADER.size:
            return None
        _kind, flags, transfer_id = XFER_SEGMENT_HEADER.unpack_from(buffer)
        position = XFER_SEGMENT_HEADER.size
        if flags & XFER_FLAG_START:  # só o primeiro segmento leva extensões
            if len(buffer) < position + U32.size:
                return None
            position += U32.size + U32.unpack_from(buffer, position)[0]
        if len(buffer) < position + U64.size:
            return None
        length = U64.unpack_from(buffer, position)[0]
        position += U64.size
        end = position + length
        if len(buffer) < end:
            return None
        if flags & XFER_FLAG_START:
            self._transfers[transfer_id] = _Transfer()
        transfer = self._transfers.get(transfer_id)
        if transfer is None:
            return end  # o início desta transferência passou antes de a captura a seguir
        transfer.data.extend(buffer[position:end])
        transfer.message_bytes += end
        if flags & XFER_FLAG_END:
            del self._transfers[transfer_id]
            completed.append(
                WireBundle(
                    ts_ms,
                    self._src,
                    self._dst,
                    transfer_id,
                    bytes(transfer.data),
                    transfer.message_bytes,
                )
            )
        return end


def _sess_init_length(buffer: bytearray) -> int | None:
    if len(buffer) < SESS_INIT_FIXED.size:
        return None
    node_id_length = SESS_INIT_FIXED.unpack_from(buffer)[-1]
    extensions_at = SESS_INIT_FIXED.size + node_id_length
    if len(buffer) < extensions_at + U32.size:
        return None
    size = extensions_at + U32.size + U32.unpack_from(buffer, extensions_at)[0]
    return size if len(buffer) >= size else None


# ----- remontagem TCP ------------------------------------------------------


@dataclass
class _Flow:
    next_seq: int
    stream: TcpclStream
    pending: dict[int, bytes] = field(default_factory=dict)


class TcpclCapture:
    """Junta segmentos TCP por fluxo e extrai os bundles transferidos.

    Um fluxo é seguido desde o SYN. As sessões TCPCL do dtn7-rs são longas, por
    isso uma sessão que já estava aberta quando a captura começou é adotada no
    primeiro segmento que forma, sozinho, mensagens TCPCL completas (um
    KEEPALIVE, um XFER_ACK ou uma transferência pequena inteira); daí em diante
    a remontagem é exata.
    """

    def __init__(self, port: int = TCPCL_PORT) -> None:
        self._port = port
        self._flows: dict[tuple[str, int, str, int], _Flow] = {}

    def feed(self, segment: TcpSegment) -> list[WireBundle]:
        if self._port not in (segment.sport, segment.dport):
            return []
        if segment.flags & TCP_SYN:
            self._flows[segment.flow] = _Flow(
                next_seq=(segment.seq + 1) % SEQUENCE_SPACE,
                stream=TcpclStream(segment.src, segment.dst),
            )
            return []
        flow = self._flows.get(segment.flow)
        if flow is None:
            return self._adopt_mid_session(segment)
        bundles = _deliver_in_order(flow, segment)
        if segment.flags & (TCP_FIN | TCP_RST):
            del self._flows[segment.flow]
        return bundles

    def _adopt_mid_session(self, segment: TcpSegment) -> list[WireBundle]:
        if not segment.payload or segment.flags & (TCP_FIN | TCP_RST):
            return []
        stream = TcpclStream(segment.src, segment.dst, after_contact=True)
        bundles = stream.feed(segment.payload, segment.ts_ms)
        if not stream.aligned:
            return []  # segmento a meio de uma mensagem: espera por uma fronteira
        self._flows[segment.flow] = _Flow(
            next_seq=(segment.seq + len(segment.payload)) % SEQUENCE_SPACE, stream=stream
        )
        return bundles


def _deliver_in_order(flow: _Flow, segment: TcpSegment) -> list[WireBundle]:
    """Entrega à sessão TCPCL os bytes contíguos; guarda os que chegam adiantados."""
    if segment.payload:
        flow.pending[segment.seq] = segment.payload
    bundles: list[WireBundle] = []
    progressed = True
    while progressed:
        progressed = False
        for seq, payload in list(flow.pending.items()):
            already_seen = (flow.next_seq - seq) % SEQUENCE_SPACE
            if already_seen >= HALF_SEQUENCE_SPACE:
                continue  # começa depois de um buraco: espera pelos bytes em falta
            del flow.pending[seq]
            fresh = payload[already_seen:]  # vazio se for retransmissão
            if fresh:
                flow.next_seq = (flow.next_seq + len(fresh)) % SEQUENCE_SPACE
                bundles += flow.stream.feed(fresh, segment.ts_ms)
                progressed = True
    return bundles


class WireTap:
    """pcap em bruto -> bundles completos, pela ordem em que acabam de passar."""

    def __init__(self, port: int = TCPCL_PORT) -> None:
        self._pcap = PcapParser()
        self._tcp = TcpclCapture(port)

    def feed(self, data: bytes) -> list[WireBundle]:
        return [bundle for segment in self._pcap.feed(data) for bundle in self._tcp.feed(segment)]
