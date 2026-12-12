#!/usr/bin/env python3
"""Sonda de transporte: executar no contentor do BPA, sem regras de xadrez."""
import argparse
import base64
import json
import re
from pathlib import Path
from urllib.parse import quote
from urllib.request import urlopen

import cbor2
import websocket

BASE = "http://127.0.0.1:3000"


def get(path):
    with urlopen(BASE + path, timeout=5) as response:
        return response.read()


def eid(value):
    if value[0] == 1:
        return "dtn:none" if value[1] == 0 else "dtn:" + value[1]
    if value[0] == 2:
        return f"ipn:{value[1][0]}.{value[1][1]}"
    raise ValueError(f"Esquema EID não suportado pela sonda: {value[0]}")


def describe(raw, output):
    blocks = cbor2.loads(raw)
    primary = blocks[0]
    if primary[0] != 7:
        raise ValueError("A sonda esperava BPv7")
    payloads = [block[4] for block in blocks[1:] if block[0] == 1]
    if len(payloads) != 1:
        raise ValueError("Esperado um Payload Block")
    if output:
        Path(output).write_bytes(raw)
    src = eid(primary[4])
    return {
        "received": True,
        "bundle_id": f"{src}-{primary[6][0]}-{primary[6][1]}",
        "src": src,
        "dst": eid(primary[3]),
        "version": primary[0],
        "primary_crc_type": primary[2],
        "crc_verified_by_probe": False,
        "creation_timestamp": primary[6],
        "lifetime_ms": primary[7],
        "block_types": [block[0] for block in blocks[1:]],
        "size_bytes": len(raw),
        "payload": payloads[0].decode("utf-8"),
        "bytes_origin": "reserializacao_da_API_do_BPA",
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["send", "receive", "status", "download", "ws-receive"])
    parser.add_argument("--endpoint", default="lab")
    parser.add_argument("--destination")
    parser.add_argument("--payload")
    parser.add_argument("--lifetime-ms", type=int, default=300000)
    parser.add_argument("--bundle-id")
    parser.add_argument("--output")
    parser.add_argument("--timeout", type=float, default=10)
    parser.add_argument("--resource", choices=["nodeid", "eids", "peers", "bundles", "store", "info"], default="bundles")
    args = parser.parse_args()
    if args.action == "status":
        raw = get("/status/" + args.resource).decode()
        try:
            result = json.loads(raw)
        except json.JSONDecodeError:
            result = raw
    elif args.action in {"receive", "download"}:
        path = ("/endpoint?" + quote(args.endpoint, safe=":/")) if args.action == "receive" else ("/download?" + quote(args.bundle_id, safe=":/"))
        raw = get(path)
        result = {"received": False} if raw == b"Nothing to receive" else describe(raw, args.output)
    else:
        node = get("/status/nodeid").decode().strip()
        local_eid = node.rstrip("/") + "/" + args.endpoint
        ws = websocket.create_connection("ws://127.0.0.1:3000/ws", timeout=args.timeout)
        try:
            ws.send("/json")
            mode = ws.recv()
            if not isinstance(mode, str) or not mode.startswith("200"):
                raise RuntimeError(f"Modo JSON recusado: {mode!r}")
            if args.action == "ws-receive":
                ws.send("/subscribe " + local_eid)
                response = ws.recv()
                if not isinstance(response, str) or not response.startswith("200"):
                    raise RuntimeError(f"Subscrição recusada: {response!r}")
                result = json.loads(ws.recv())
                result["payload"] = base64.b64decode(result["data"]).decode("utf-8")
            else:
                if not args.destination or args.payload is None or args.lifetime_ms <= 0:
                    parser.error("send requer destination, payload e lifetime positivo")
                message = {
                    "src": local_eid,
                    "dst": args.destination,
                    "delivery_notification": False,
                    "lifetime": args.lifetime_ms,
                    "data": base64.b64encode(args.payload.encode("utf-8")).decode("ascii"),
                }
                # O BPA espera um frame BINÁRIO com o objeto JSON codificado em UTF-8.
                ws.send_binary(json.dumps(message).encode("utf-8"))
                response = ws.recv()
                match = re.fullmatch(r"200 Sent bundle (.+) with (\d+) bytes", response)
                if not match:
                    raise RuntimeError(f"Envio recusado: {response!r}")
                result = {"bundle_id": match[1], "payload_bytes": int(match[2]), "response": response}
        finally:
            ws.close()
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()

