"""Representação JSON de um bundle descodificado, partilhada pelo inspetor
da aplicação e pela telemetria (bytes capturados no fio)."""

from __future__ import annotations

import json
from typing import Any

from dtn_chess.bp.codec import BundleDecodeError, DecodedBundle, decode_bundle


def inspect_bytes(cbor: bytes) -> dict[str, Any]:
    """Os bytes como o inspetor os mostra: hexadecimal, blocos descodificados ou erro."""
    try:
        decoded: dict[str, Any] | None = decoded_to_dict(decode_bundle(cbor))
        error = None
    except BundleDecodeError as failure:
        decoded, error = None, str(failure)
    return {"size_bytes": len(cbor), "hex": cbor.hex(), "decoded": decoded, "error": error}


def decoded_to_dict(decoded: DecodedBundle) -> dict[str, Any]:
    return {
        "bundle_id": decoded.bundle_id,
        "size_bytes": decoded.size_bytes,
        "source": decoded.source,
        "destination": decoded.destination,
        "report_to": decoded.report_to,
        "creation_dtn_ms": decoded.creation_dtn_ms,
        "creation_sequence": decoded.creation_sequence,
        "lifetime_ms": decoded.lifetime_ms,
        "all_crcs_verified": decoded.all_crcs_verified,
        "diagnostic": decoded.diagnostic,
        "blocks": [
            {
                "kind": block.kind,
                "title": block.title,
                "block_type": block.block_type,
                "block_number": block.block_number,
                "span": {"start": block.span.start, "end": block.span.end},
                "flags": block.flags,
                "fields": [
                    {"name": item.name, "value": _jsonable(item.value), "display": item.display}
                    for item in block.fields
                ],
                "crc": {
                    "type": int(block.crc.crc_type),
                    "label": block.crc.crc_type.label,
                    "value_hex": block.crc.value_hex,
                    "computed_hex": block.crc.computed_hex,
                    "verified": block.crc.verified,
                },
            }
            for block in decoded.blocks
        ],
    }


def _jsonable(value: Any) -> Any:
    if isinstance(value, bytes):
        return value.hex()
    try:
        json.dumps(value)
    except TypeError:
        return str(value)
    return value
