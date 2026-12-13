"""Descodificação de bundles BPv7 (RFC 9171, secção 4) para o inspetor.

Recebe bytes produzidos pelo BPA e devolve a estrutura de blocos com o
intervalo de bytes de cada bloco, para que o hexadecimal mostrado corresponda
exatamente aos bytes recebidos. Os CRCs são verificados sobre esses mesmos
bytes, com o campo CRC substituído por zeros (RFC 9171, 4.2.1).

Este módulo nunca constrói bundles: só lê os que o BPA criou.
"""

from __future__ import annotations

import io
from dataclasses import dataclass, field
from enum import IntEnum
from typing import Any

import cbor2

from dtn_chess.bp import crc
from dtn_chess.bp.crc import CrcType
from dtn_chess.bp.identity import dtn_ms_to_iso

BPV7_VERSION = 7

CBOR_INDEFINITE_ARRAY = 0x9F
CBOR_BREAK = 0xFF
CBOR_MAJOR_TYPE_SHIFT = 5
CBOR_ADDITIONAL_INFO_MASK = 0x1F
CBOR_MAJOR_ARRAY = 4
CBOR_ONE_BYTE_LENGTH = 24
CBOR_TWO_BYTE_LENGTH = 25
CBOR_FOUR_BYTE_LENGTH = 26
CBOR_EIGHT_BYTE_LENGTH = 27

EID_SCHEME_DTN = 1
EID_SCHEME_IPN = 2
DTN_NONE_SSP = 0

PRIMARY_FIELDS_MIN = 8
PRIMARY_FIELDS_FRAGMENT = 10
CANONICAL_FIELDS_MIN = 5

# Índices dos campos do Primary Block (RFC 9171, 4.3.1).
P_VERSION, P_FLAGS, P_CRC_TYPE, P_DESTINATION, P_SOURCE, P_REPORT_TO = range(6)
P_CREATION, P_LIFETIME, P_FRAGMENT_OFFSET, P_TOTAL_LENGTH = range(6, 10)
# Índices dos campos de um bloco canónico (RFC 9171, 4.3.2).
C_TYPE, C_NUMBER, C_FLAGS, C_CRC_TYPE, C_DATA = range(5)

# Flags de controlo do bundle (RFC 9171, 4.2.3).
FLAG_IS_FRAGMENT = 0x000001
BUNDLE_FLAGS = {
    FLAG_IS_FRAGMENT: "is_fragment",
    0x000002: "payload_is_admin_record",
    0x000004: "must_not_fragment",
    0x000020: "acknowledgement_requested",
    0x000040: "status_time_requested",
    0x004000: "report_reception",
    0x010000: "report_forwarding",
    0x020000: "report_delivery",
    0x040000: "report_deletion",
}
# Flags de controlo de bloco (RFC 9171, 4.2.4).
BLOCK_FLAGS = {
    0x01: "replicate_in_fragments",
    0x02: "report_if_unprocessable",
    0x04: "delete_bundle_if_unprocessable",
    0x10: "discard_block_if_unprocessable",
}


class BlockType(IntEnum):
    PAYLOAD = 1
    PREVIOUS_NODE = 6
    BUNDLE_AGE = 7
    HOP_COUNT = 10
    BLOCK_INTEGRITY = 11
    BLOCK_CONFIDENTIALITY = 12


BLOCK_NAMES = {
    BlockType.PAYLOAD: "Payload Block",
    BlockType.PREVIOUS_NODE: "Previous Node Block",
    BlockType.BUNDLE_AGE: "Bundle Age Block",
    BlockType.HOP_COUNT: "Hop Count Block",
    BlockType.BLOCK_INTEGRITY: "Block Integrity Block (BPSec)",
    BlockType.BLOCK_CONFIDENTIALITY: "Block Confidentiality Block (BPSec)",
}


class BundleDecodeError(ValueError):
    """Bytes que não formam um bundle BPv7 bem estruturado."""


@dataclass(frozen=True)
class ByteSpan:
    start: int
    end: int

    @property
    def length(self) -> int:
        return self.end - self.start


@dataclass(frozen=True)
class CrcCheck:
    crc_type: CrcType
    value_hex: str | None
    computed_hex: str | None
    verified: bool | None
    """None quando o bloco não tem CRC; True/False só depois de recalculado."""


@dataclass(frozen=True)
class BlockField:
    name: str
    value: Any
    display: str


@dataclass(frozen=True)
class DecodedBlock:
    kind: str
    title: str
    block_type: int | None
    block_number: int | None
    span: ByteSpan
    fields: list[BlockField]
    crc: CrcCheck
    flags: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class DecodedBundle:
    size_bytes: int
    blocks: list[DecodedBlock]
    bundle_id: str
    source: str
    destination: str
    report_to: str
    creation_dtn_ms: int
    creation_sequence: int
    lifetime_ms: int
    payload: bytes | None
    diagnostic: Any

    @property
    def all_crcs_verified(self) -> bool:
        checks = [block.crc.verified for block in self.blocks if block.crc.verified is not None]
        return bool(checks) and all(checks)

    @property
    def previous_node(self) -> str | None:
        """Nó que enviou o bundle neste salto (Previous Node Block, RFC 9171 4.4.1)."""
        for block in self.blocks:
            if block.block_type == BlockType.PREVIOUS_NODE:
                return next((f.value for f in block.fields if f.name == "previous_node"), None)
        return None


def decode_bundle(data: bytes) -> DecodedBundle:
    if not data:
        raise BundleDecodeError("Bundle vazio")
    items = _top_level_items(data)
    if not items:
        raise BundleDecodeError("Bundle sem blocos")
    primary_value, primary_span = items[0]
    primary = _decode_primary(primary_value, data, primary_span)
    canonicals = [_decode_canonical(value, data, span) for value, span in items[1:]]
    if not canonicals or canonicals[-1].block_type != BlockType.PAYLOAD:
        raise BundleDecodeError("O último bloco de um bundle BPv7 tem de ser o Payload Block")

    payload = next(
        (_payload_bytes(value) for value, _ in items[1:] if value[C_TYPE] == BlockType.PAYLOAD),
        None,
    )
    source = _eid_text(primary_value[P_SOURCE])
    creation = primary_value[P_CREATION]
    return DecodedBundle(
        size_bytes=len(data),
        blocks=[primary, *canonicals],
        bundle_id=f"{source}-{creation[0]}-{creation[1]}",
        source=source,
        destination=_eid_text(primary_value[P_DESTINATION]),
        report_to=_eid_text(primary_value[P_REPORT_TO]),
        creation_dtn_ms=creation[0],
        creation_sequence=creation[1],
        lifetime_ms=primary_value[P_LIFETIME],
        payload=payload,
        diagnostic=_diagnostic([value for value, _ in items]),
    )


# ----- estrutura CBOR -----------------------------------------------------


def _top_level_items(data: bytes) -> list[tuple[Any, ByteSpan]]:
    """Itens do array exterior com o intervalo exato de bytes de cada um."""
    stream = io.BytesIO(data)
    head = data[0]
    if head == CBOR_INDEFINITE_ARRAY:
        stream.seek(1)
        count = None
    elif head >> CBOR_MAJOR_TYPE_SHIFT == CBOR_MAJOR_ARRAY:
        count = _definite_length(stream)
    else:
        raise BundleDecodeError("Um bundle BPv7 é um array CBOR")
    decoder = cbor2.CBORDecoder(stream)
    items: list[tuple[Any, ByteSpan]] = []
    while True:
        if count is not None and len(items) == count:
            break
        start = stream.tell()
        if count is None:
            marker = stream.read(1)
            if not marker:
                raise BundleDecodeError("Array indefinido sem marca de fim")
            if marker[0] == CBOR_BREAK:
                break
            stream.seek(start)
        try:
            value = decoder.decode()
        except cbor2.CBORDecodeError as error:
            raise BundleDecodeError(f"CBOR inválido no byte {start}: {error}") from error
        items.append((value, ByteSpan(start, stream.tell())))
    if stream.tell() != len(data):
        raise BundleDecodeError("Bytes a mais depois do fim do bundle")
    return items


def _definite_length(stream: io.BytesIO) -> int:
    head = stream.read(1)[0]
    info = head & CBOR_ADDITIONAL_INFO_MASK
    if info < CBOR_ONE_BYTE_LENGTH:
        return info
    sizes = {
        CBOR_ONE_BYTE_LENGTH: 1,
        CBOR_TWO_BYTE_LENGTH: 2,
        CBOR_FOUR_BYTE_LENGTH: 4,
        CBOR_EIGHT_BYTE_LENGTH: 8,
    }
    if info not in sizes:
        raise BundleDecodeError("Comprimento de array CBOR inválido")
    return int.from_bytes(stream.read(sizes[info]), "big")


# ----- blocos -------------------------------------------------------------


def _decode_primary(value: Any, data: bytes, span: ByteSpan) -> DecodedBlock:
    if not isinstance(value, list) or len(value) < PRIMARY_FIELDS_MIN:
        raise BundleDecodeError("Primary Block mal formado")
    if value[P_VERSION] != BPV7_VERSION:
        raise BundleDecodeError(f"Versão do Bundle Protocol não suportada: {value[P_VERSION]}")
    flags = int(value[P_FLAGS])
    crc_type = CrcType(value[P_CRC_TYPE])
    creation_ms, creation_seq = value[P_CREATION]
    fields = [
        BlockField("version", value[P_VERSION], str(value[P_VERSION])),
        BlockField(
            "bundle_control_flags", flags, f"0x{flags:06x} ({_flag_list(flags, BUNDLE_FLAGS)})"
        ),
        BlockField("crc_type", int(crc_type), f"{int(crc_type)} ({crc_type.label})"),
        BlockField("destination", _eid_text(value[P_DESTINATION]), _eid_text(value[P_DESTINATION])),
        BlockField("source", _eid_text(value[P_SOURCE]), _eid_text(value[P_SOURCE])),
        BlockField("report_to", _eid_text(value[P_REPORT_TO]), _eid_text(value[P_REPORT_TO])),
        BlockField(
            "creation_timestamp",
            [creation_ms, creation_seq],
            f"{creation_ms} ms DTN ({dtn_ms_to_iso(creation_ms)}), seq {creation_seq}",
        ),
        BlockField("lifetime_ms", value[P_LIFETIME], f"{value[P_LIFETIME]} ms"),
    ]
    has_fragment_fields = len(value) >= PRIMARY_FIELDS_FRAGMENT and flags & FLAG_IS_FRAGMENT
    if has_fragment_fields:
        fields.append(
            BlockField("fragment_offset", value[P_FRAGMENT_OFFSET], str(value[P_FRAGMENT_OFFSET]))
        )
        fields.append(
            BlockField("total_adu_length", value[P_TOTAL_LENGTH], str(value[P_TOTAL_LENGTH]))
        )
    return DecodedBlock(
        kind="primary",
        title="Primary Block",
        block_type=None,
        block_number=0,
        span=span,
        fields=fields,
        crc=_check_crc(crc_type, value[-1] if crc_type is not CrcType.NONE else None, data, span),
        flags=_flag_names(flags, BUNDLE_FLAGS),
    )


def _decode_canonical(value: Any, data: bytes, span: ByteSpan) -> DecodedBlock:
    if not isinstance(value, list) or len(value) < CANONICAL_FIELDS_MIN:
        raise BundleDecodeError("Bloco canónico mal formado")
    block_type = int(value[C_TYPE])
    flags = int(value[C_FLAGS])
    crc_type = CrcType(value[C_CRC_TYPE])
    raw = value[C_DATA]
    if not isinstance(raw, bytes):
        raise BundleDecodeError("Os dados de um bloco canónico são uma byte string CBOR")
    title = BLOCK_NAMES.get(block_type, f"Bloco desconhecido (tipo {block_type})")
    fields = [
        BlockField("block_type", block_type, str(block_type)),
        BlockField("block_number", value[C_NUMBER], str(value[C_NUMBER])),
        BlockField(
            "block_control_flags", flags, f"0x{flags:02x} ({_flag_list(flags, BLOCK_FLAGS)})"
        ),
        BlockField("crc_type", int(crc_type), f"{int(crc_type)} ({crc_type.label})"),
        *_block_specific_fields(block_type, raw),
    ]
    return DecodedBlock(
        kind="canonical",
        title=title,
        block_type=block_type,
        block_number=int(value[C_NUMBER]),
        span=span,
        fields=fields,
        crc=_check_crc(crc_type, value[-1] if crc_type is not CrcType.NONE else None, data, span),
        flags=_flag_names(flags, BLOCK_FLAGS),
    )


def _block_specific_fields(block_type: int, raw: bytes) -> list[BlockField]:
    if block_type == BlockType.PAYLOAD:
        return [
            BlockField("data_length", len(raw), f"{len(raw)} bytes"),
            BlockField("data_utf8", _utf8_or_none(raw), _utf8_or_none(raw) or "(binário)"),
        ]
    inner = cbor2.loads(raw)
    if block_type == BlockType.PREVIOUS_NODE:
        return [BlockField("previous_node", _eid_text(inner), _eid_text(inner))]
    if block_type == BlockType.BUNDLE_AGE:
        return [BlockField("bundle_age_ms", inner, f"{inner} ms")]
    if block_type == BlockType.HOP_COUNT:
        limit, count = inner
        return [
            BlockField("hop_limit", limit, str(limit)),
            BlockField("hop_count", count, str(count)),
        ]
    return [BlockField("data_hex", raw.hex(), raw.hex())]


def _check_crc(crc_type: CrcType, value: Any, data: bytes, span: ByteSpan) -> CrcCheck:
    if crc_type is CrcType.NONE:
        return CrcCheck(crc_type, None, None, None)
    if not isinstance(value, bytes) or len(value) != crc_type.value_size:
        return CrcCheck(crc_type, None, None, False)
    block = bytearray(data[span.start : span.end])
    # O valor do CRC é o último elemento do bloco e ocupa os últimos bytes da codificação.
    block[-crc_type.value_size :] = bytes(crc_type.value_size)
    computed = crc.compute(crc_type, bytes(block))
    return CrcCheck(crc_type, value.hex(), computed.hex(), computed == value)


# ----- utilitários --------------------------------------------------------


def _eid_text(value: Any) -> str:
    scheme, ssp = value
    if scheme == EID_SCHEME_DTN:
        return "dtn:none" if ssp == DTN_NONE_SSP else f"dtn:{ssp}"
    if scheme == EID_SCHEME_IPN:
        node, service = ssp
        return f"ipn:{node}.{service}"
    raise BundleDecodeError(f"Esquema de EID desconhecido: {scheme}")


def _payload_bytes(value: Any) -> bytes:
    return bytes(value[C_DATA])


def _utf8_or_none(raw: bytes) -> str | None:
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        return None


def _flag_names(flags: int, names: dict[int, str]) -> list[str]:
    return [name for bit, name in names.items() if flags & bit]


def _flag_list(flags: int, names: dict[int, str]) -> str:
    return ", ".join(_flag_names(flags, names)) or "nenhuma"


def _diagnostic(value: Any) -> Any:
    """Estrutura CBOR descodificada, com byte strings em hexadecimal (para JSON)."""
    if isinstance(value, bytes):
        return {"bstr": value.hex(), "length": len(value)}
    if isinstance(value, list):
        return [_diagnostic(item) for item in value]
    if isinstance(value, dict):
        return {str(key): _diagnostic(item) for key, item in value.items()}
    return value
