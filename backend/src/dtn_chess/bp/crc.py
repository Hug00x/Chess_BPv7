"""CRCs do BPv7 (RFC 9171, 4.2.1) para verificação no inspetor.

- tipo 1: CRC-16/X-25 (refletido, polinómio 0x1021, init 0xFFFF, xorout 0xFFFF);
- tipo 2: CRC-32C/Castagnoli (refletido, polinómio 0x1EDC6F41, init e xorout 0xFFFFFFFF).

São os mesmos algoritmos usados pela biblioteca bp7 do BPA (CRC_16_IBM_SDLC e
CRC_32_ISCSI). O inspetor só verifica; nunca calcula CRCs para bundles a enviar.
"""

from __future__ import annotations

from enum import IntEnum

BITS_PER_BYTE = 8
BYTE_MASK = 0xFF

CRC16_X25_POLY_REFLECTED = 0x8408
CRC16_X25_INIT = 0xFFFF
CRC16_X25_XOROUT = 0xFFFF
CRC16_BYTES = 2

CRC32C_POLY_REFLECTED = 0x82F63B78
CRC32C_INIT = 0xFFFFFFFF
CRC32C_XOROUT = 0xFFFFFFFF
CRC32C_BYTES = 4


class CrcType(IntEnum):
    NONE = 0
    CRC16_X25 = 1
    CRC32C = 2

    @property
    def value_size(self) -> int:
        return {CrcType.NONE: 0, CrcType.CRC16_X25: CRC16_BYTES, CrcType.CRC32C: CRC32C_BYTES}[self]

    @property
    def label(self) -> str:
        return {
            CrcType.NONE: "sem CRC",
            CrcType.CRC16_X25: "CRC-16/X-25",
            CrcType.CRC32C: "CRC-32C",
        }[self]


def _reflected_table(polynomial: int) -> tuple[int, ...]:
    table = []
    for byte in range(BYTE_MASK + 1):
        value = byte
        for _ in range(BITS_PER_BYTE):
            value = (value >> 1) ^ polynomial if value & 1 else value >> 1
        table.append(value)
    return tuple(table)


_CRC16_TABLE = _reflected_table(CRC16_X25_POLY_REFLECTED)
_CRC32C_TABLE = _reflected_table(CRC32C_POLY_REFLECTED)


def crc16_x25(data: bytes) -> int:
    value = CRC16_X25_INIT
    for byte in data:
        value = (value >> BITS_PER_BYTE) ^ _CRC16_TABLE[(value ^ byte) & BYTE_MASK]
    return value ^ CRC16_X25_XOROUT


def crc32c(data: bytes) -> int:
    value = CRC32C_INIT
    for byte in data:
        value = (value >> BITS_PER_BYTE) ^ _CRC32C_TABLE[(value ^ byte) & BYTE_MASK]
    return value ^ CRC32C_XOROUT


def compute(crc_type: CrcType, data: bytes) -> bytes:
    """Valor do CRC em big-endian, tal como aparece no campo CRC do bloco."""
    if crc_type is CrcType.CRC16_X25:
        return crc16_x25(data).to_bytes(CRC16_BYTES, "big")
    if crc_type is CrcType.CRC32C:
        return crc32c(data).to_bytes(CRC32C_BYTES, "big")
    raise ValueError("Bloco sem CRC")
