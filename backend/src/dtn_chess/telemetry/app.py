"""API HTTP/WebSocket da telemetria, só em 127.0.0.1 e só para origens conhecidas."""

from __future__ import annotations

import asyncio
import contextlib
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI, HTTPException, Request, WebSocket
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from starlette.websockets import WebSocketDisconnect

from dtn_chess.telemetry.lab import ContactAction, ContactPair, LabError
from dtn_chess.telemetry.observer import LabObserver

HTTP_FORBIDDEN = 403
HTTP_BAD_GATEWAY = 502
WS_POLICY_VIOLATION = 1008


class ContactRequest(BaseModel):
    action: ContactAction


def create_telemetry_app(observer: LabObserver, allowed_origins: list[str]) -> FastAPI:
    stop = asyncio.Event()

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        task = asyncio.create_task(observer.run(stop))
        try:
            yield
        finally:
            stop.set()
            with contextlib.suppress(asyncio.CancelledError):
                await task

    app = FastAPI(title="DTN Chess — telemetria do laboratório", lifespan=lifespan)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=allowed_origins,
        allow_methods=["GET", "POST"],
        allow_headers=["content-type"],
    )

    @app.get("/api/telemetry/snapshot")
    async def snapshot() -> dict[str, Any]:
        return observer.snapshot()

    @app.get("/api/telemetry/bundle")
    async def bundle(bundle_id: str) -> dict[str, Any]:
        """Bytes de cada salto do bundle, tal como passaram no fio (TCPCLv4)."""
        return {"bundle_id": bundle_id, "observations": observer.observations(bundle_id)}

    @app.post("/api/telemetry/contacts/{pair}")
    async def set_contact(pair: ContactPair, body: ContactRequest) -> dict[str, Any]:
        if not observer.contact_control:
            raise HTTPException(HTTP_FORBIDDEN, "Controlo de contactos desativado")
        try:
            observed = await observer.set_contact(pair, body.action)
        except LabError as error:
            raise HTTPException(HTTP_BAD_GATEWAY, str(error)) from error
        return {"pair": pair.value, "action": body.action.value, "observed": observed}

    @app.websocket("/api/telemetry/live")
    async def live(websocket: WebSocket) -> None:
        if websocket.headers.get("origin") not in allowed_origins:
            await websocket.close(code=WS_POLICY_VIOLATION)
            return
        await websocket.accept()
        queue = observer.connect()
        try:
            await websocket.send_json({"type": "hello", "snapshot": observer.snapshot()})
            while True:
                await websocket.send_json(await queue.get())
        except (WebSocketDisconnect, RuntimeError, OSError):
            pass
        finally:
            observer.disconnect(queue)

    @app.get("/healthz")
    async def health(_: Request) -> dict[str, str]:
        return {"status": "ok"}

    return app
